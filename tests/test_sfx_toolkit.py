"""Offline unit tests for `game_sound_effects_creator` (`gsfx`)."""
from __future__ import annotations

import json
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from game_sound_effects_creator import DEFAULT_SR, SHIPPED_REAL_SOURCES
from game_sound_effects_creator.analyzer import detect_hits, inspect_clip
from game_sound_effects_creator.audition import write_audition_html
from game_sound_effects_creator.audio_io import decode_audio, encode_m4a, read_wav_float32, write_wav_pcm16
from game_sound_effects_creator.dsp import (
    balance_lows, band_share_db, integrated_lufs, loop_seam_delta_db,
    momentary_lufs, normalize_loudness, onset_ms, tile_seamless_loop,
)
from game_sound_effects_creator.omni_runner import parse_endpoints
from game_sound_effects_creator.prompt_lint import lint_manifest, lint_task
from game_sound_effects_creator.provenance import install_selected_keys, record_ledger_entry, should_skip_cc0_overwrite
from game_sound_effects_creator.qa import format_markdown_table, validate_bank
from game_sound_effects_creator.slicer import process_one_task

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_wave_extensible_stereo(path: Path, samples: np.ndarray, sr: int = DEFAULT_SR) -> None:
    """Write a WAVE_FORMAT_EXTENSIBLE (tag 65534 / 0xFFFE) stereo PCM-16 WAV like macOS afconvert."""
    pcm = np.round(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    channels = 2
    bits = 16
    block_align = channels * 2
    byte_rate = sr * block_align
    subfmt_pcm_guid = struct.pack("<HHI8s", 1, 0, 0x0010, b"\x80\x00\x00\xaa\x00\x38\x9b\x71")
    fmt_body = struct.pack("<HHIIHHHHI", 0xFFFE, channels, sr, byte_rate, block_align, bits, 22, bits, 3) + subfmt_pcm_guid
    riff_body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body + b"data" + struct.pack("<I", len(pcm)) + pcm
    path.write_bytes(b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body)


def _synth_hit_track(hit_times: list[float], dur_s: float = 10.0, sub_only: bool = False) -> np.ndarray:
    rng = np.random.default_rng(42)
    n = int(dur_s * DEFAULT_SR)
    y = np.zeros(n, dtype=np.float32)
    for t0 in hit_times:
        i0 = int(t0 * DEFAULT_SR)
        hl = int(0.45 * DEFAULT_SR)
        tt = np.arange(hl, dtype=np.float32) / DEFAULT_SR
        env = np.exp(-tt / 0.08)
        if sub_only:
            burst = np.sin(2.0 * np.pi * 70.0 * tt) * env * 0.7
        else:
            burst = (0.45 * np.sin(2.0 * np.pi * 85.0 * tt) + 0.55 * rng.standard_normal(hl).astype(np.float32)) * env * 0.6
        end = min(n, i0 + hl)
        y[i0:end] += burst[:end - i0]
    return np.clip(y, -0.95, 0.95)


class TestAudioIO(unittest.TestCase):
    def test_reads_wave_format_extensible_65534(self) -> None:
        t = np.arange(2048, dtype=np.float32) / DEFAULT_SR
        stereo = np.stack([0.4 * np.sin(2 * np.pi * 440 * t), -0.3 * np.sin(2 * np.pi * 880 * t)], axis=1)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ext.wav"
            _make_wave_extensible_stereo(p, stereo)
            arr, sr = read_wav_float32(p)
            self.assertEqual(sr, DEFAULT_SR)
            self.assertEqual(arr.shape, stereo.shape)
            self.assertLess(float(np.max(np.abs(arr - stereo))), 2e-4)

    def test_encode_decode_m4a_roundtrip(self) -> None:
        sig = _synth_hit_track([0.02], dur_s=0.6)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "hit.m4a"
            st = encode_m4a(sig, p, mono=True, bitrate=96000)
            self.assertGreater(st["size_bytes"], 500)
            self.assertGreater(st["duration"], 0.45)
            dec = decode_audio(p)
            self.assertGreater(float(np.max(np.abs(dec))), 0.1)


class TestDSP(unittest.TestCase):
    def test_balance_lows_lifts_mid_share(self) -> None:
        rng = np.random.default_rng(7)
        t = np.arange(int(0.8 * DEFAULT_SR), dtype=np.float32) / DEFAULT_SR
        sub = 0.85 * np.sin(2 * np.pi * 65 * t) * np.exp(-t / 0.25)
        mid = 0.08 * rng.standard_normal(len(t)).astype(np.float32) * np.exp(-t / 0.12)
        sig = sub + mid
        before = band_share_db(sig, 300.0, 6000.0)
        fixed = balance_lows(sig, target_mid_db=-7.0)
        after = band_share_db(fixed, 300.0, 6000.0)
        self.assertLess(before, -14.0)
        self.assertGreater(after, before + 6.0)

    def test_seamless_loop_length_and_low_seam_jump(self) -> None:
        rng = np.random.default_rng(99)
        src = (rng.standard_normal((int(8.0 * DEFAULT_SR), 2)) * 0.15).astype(np.float32)
        looped, ls, le = tile_seamless_loop(src, target_s=32.0)
        self.assertGreaterEqual(le - ls, 31.9)
        seam = loop_seam_delta_db(looped, ls, le)
        self.assertLess(seam, 2.0)

    def test_lufs_normalization_hits_target_and_respects_peak_ceiling(self) -> None:
        sig = _synth_hit_track([0.05], dur_s=1.0)
        norm = normalize_loudness(sig, -22.0)
        self.assertAlmostEqual(momentary_lufs(norm), -22.0, delta=0.2)
        capped = normalize_loudness(sig, -6.0, peak_ceiling=0.88)
        self.assertLessEqual(float(np.max(np.abs(capped))), 0.8801)
        self.assertLess(onset_ms(sig), 65.0)
        self.assertGreater(integrated_lufs(norm), -40.0)


class TestPromptLint(unittest.TestCase):
    def test_blocks_music_model_and_timestamp_overflow(self) -> None:
        bad = {
            "id": "cb_gong",
            "model": "lyria-3.5",
            "duration": 10,
            "hits": 4,
            "qa_class": "heavy",
            "prompt": "Hit a bronze gong at 1.5s, 5.2s, 9.0s, and 12.8s in a big hall with epic reverb and rich tone.",
        }
        codes = {f.code for f in lint_task(bad)}
        self.assertIn("MUSIC_MODEL_FOR_SFX", codes)
        self.assertIn("MISSING_NO_MUSIC", codes)
        self.assertIn("MISSING_NO_VOICE", codes)
        self.assertIn("TIMESTAMP_EXCEEDS_DURATION", codes)

    def test_blocks_dense_hits(self) -> None:
        dense = {
            "id": "cb_spam",
            "duration": 5,
            "hits": 6,
            "qa_class": "heavy",
            "prompt": "Unmanned dry close-miked real-world Foley hammer. ZERO background music, ZERO human voices.",
        }
        codes = {f.code for f in lint_task(dense)}
        self.assertIn("HITS_TOO_DENSE", codes)

    def test_example_manifest_passes_strict_lint(self) -> None:
        ex = REPO_ROOT / "examples" / "xiyu_wave2_manifest.json"
        if ex.is_file():
            findings = lint_manifest(ex, max_model_dur_s=15.0)
            self.assertEqual([f for f in findings if f.level == "ERROR"], [], f"Errors: {findings}")


class TestAnalyzerSlicerQA(unittest.TestCase):
    def test_detects_silent_and_missing_hits_and_non_steady_loop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            p_sil = d / "sil.wav"
            write_wav_pcm16(np.zeros(DEFAULT_SR * 2, dtype=np.float32), p_sil)
            r_sil = inspect_clip(p_sil)
            self.assertIn("SILENT", r_sil["flags"])

            p_one = d / "one.wav"
            write_wav_pcm16(_synth_hit_track([1.2], dur_s=8.0), p_one)
            r_one = inspect_clip(p_one, expected_hits=4)
            self.assertTrue(any(f.startswith("MISSING_HITS(1/4)") for f in r_one["flags"]))

            # Non-steady loop: very quiet start, loud end
            rng = np.random.default_rng(3)
            ns = rng.standard_normal(DEFAULT_SR * 6).astype(np.float32) * np.linspace(0.01, 0.5, DEFAULT_SR * 6, dtype=np.float32)
            p_ns = d / "ns.wav"
            write_wav_pcm16(ns, p_ns)
            r_ns = inspect_clip(p_ns, is_loop=True)
            self.assertTrue(any(f.startswith("NON_STEADY_LOOP") for f in r_ns["flags"]))

            # Tonal speech-rate modulated signal triggers bleed warning on non-tonal dry clip
            t = np.arange(DEFAULT_SR * 4, dtype=np.float32) / DEFAULT_SR
            mod = 0.5 + 0.5 * np.sin(2 * np.pi * 5.0 * t)
            bleed = (0.4 * np.sin(2 * np.pi * 520 * t) + 0.2 * np.sin(2 * np.pi * 1040 * t)) * mod
            p_bl = d / "bl.wav"
            write_wav_pcm16(bleed, p_bl)
            r_bl = inspect_clip(p_bl, is_loop=True, allow_tonal=False, no_voice=True)
            self.assertTrue(any(f.startswith("POSSIBLE_MUSIC_OR_VOICE_BLEED") for f in r_bl["flags"]))

    def test_end_to_end_slice_qa_audition_and_install(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            raw_wav = d / "cb_ram.wav"
            write_wav_pcm16(_synth_hit_track([1.0, 3.5, 6.0, 8.3], dur_s=10.0), raw_wav)
            task = {
                "id": "cb_ram", "category": "combat", "qa_class": "heavy",
                "hits": 4, "stereo": False, "role_lufs": -16.0, "label": "Ram Hit",
            }
            new_dir = d / "new"
            ent, rep = process_one_task(task, raw_wav, new_dir, role_lufs=-16.0, source_tag="ai_sfx")
            self.assertEqual(len(ent["files"]), 4)
            self.assertEqual(rep["flags"], [])
            (new_dir / "manifest.json").write_text(json.dumps({"sounds": {"cb_ram": ent}}), encoding="utf-8")

            errs, nm = validate_bank(new_dir / "manifest.json", specs={"cb_ram": task})
            self.assertEqual(errs, [], f"QA errors: {errs}")
            self.assertLessEqual(nm["cb_ram"]["onset_max_ms"], 20.0)
            self.assertIn("cb_ram", format_markdown_table(nm))

            # Fail-closed check: reject dishonest DSP source
            bad_ent = dict(ent, source="dsp")
            (new_dir / "bad.json").write_text(json.dumps({"sounds": {"cb_ram": bad_ent}}), encoding="utf-8")
            bad_errs, _ = validate_bank(new_dir / "bad.json", base_dir=new_dir, specs={"cb_ram": task})
            self.assertTrue(any("source 'dsp'" in e for e in bad_errs))

            # HTML audition generation
            html_out = d / "audition.html"
            write_audition_html(new_dir, html_out, metrics=nm, flags_map={"cb_ram": ["TEST_FLAG"]})
            htxt = html_out.read_text(encoding="utf-8")
            self.assertIn("cb_ram", htxt)
            self.assertIn("TEST_FLAG", htxt)

            # Safe 1:1 install & overwrite guard & ledger
            prod = d / "prod"
            (prod / "combat").mkdir(parents=True)
            for f in ent["files"]:
                (prod / f).write_bytes(b"old")
            (prod / "manifest.json").write_text(json.dumps({"sounds": {"cb_ram": dict(ent, source="cc0")}}), encoding="utf-8")
            copied = install_selected_keys(new_dir, prod, ["cb_ram"], source_label="ai_sfx", backup_dir=d / "bak")
            self.assertEqual(len(copied), 4)
            self.assertTrue((d / "bak" / ent["files"][0]).is_file())
            self.assertTrue(should_skip_cc0_overwrite({"source": "ai_sfx"}, explicit_key=False))
            self.assertFalse(should_skip_cc0_overwrite({"source": "ai_sfx"}, explicit_key=True))

            ledger = d / "ledger.json"
            rec = record_ledger_entry(
                ledger, rel_asset_path="assets/audio/sfx/combat/cb_ram_1.m4a",
                abs_asset_path=prod / ent["files"][0], source_kind="ai_audio_sfx",
                model="gemini-omni-1.2-flash", prompt="Unmanned close-miked oak battering ram Foley test prompt.",
                needs_commercial_rerender=True,
            )
            self.assertEqual(rec["prompt_status"], "exact")
            self.assertEqual(len(rec["sha256"]), 64)

    def test_parse_endpoints_and_sources_ssot(self) -> None:
        eps = parse_endpoints("aistudio.google.com/gemini-omni-1.2-flash, example.com/m1")
        self.assertEqual(eps, [("aistudio.google.com", "gemini-omni-1.2-flash"), ("example.com", "m1")])
        self.assertIn("ai_sfx", SHIPPED_REAL_SOURCES)
        self.assertNotIn("dsp", SHIPPED_REAL_SOURCES)

    def test_bank_audit_dc_offset_clone_variants_and_budget(self) -> None:
        from game_sound_effects_creator.bank_audit import audit_sfx_bank
        from game_sound_effects_creator.dsp import dc_offset_abs, true_peak_dbtp

        sig_ok = _synth_hit_track([0.05], dur_s=0.6)
        self.assertLess(dc_offset_abs(sig_ok), 0.01)
        # Demonstrates real inter-sample true peak: clipped white-noise transient at 0.95 can exceed 0 dBTP,
        # while headroom-attenuated signal stays strictly below -1.0 dBTP
        self.assertLess(true_peak_dbtp(sig_ok * 0.5), -1.0)

        sig_dc = np.clip(sig_ok * 0.4 + 0.12, -0.95, 0.95).astype(np.float32)
        self.assertGreater(dc_offset_abs(sig_dc), 0.05)

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            write_wav_pcm16(sig_ok * 0.5, d / "hit_1.wav")
            write_wav_pcm16(sig_ok * 0.5, d / "hit_2.wav")  # exact clone -> triggers anti-fatigue warning
            write_wav_pcm16(sig_dc, d / "bad_dc.wav")       # DC offset -> triggers error

            man_ok = d / "man_ok.json"
            man_ok.write_text(json.dumps({
                "sounds": {"cb_hit": {"source": "ai_sfx", "files": ["hit_1.wav", "hit_2.wav"]}}
            }), encoding="utf-8")
            res_ok = audit_sfx_bank(man_ok, base_dir=d, max_disk_mb=5.0)
            self.assertTrue(res_ok["ok"], f"Unexpected errors: {res_ok['errors']}")
            self.assertTrue(res_ok["requires_steam_ai_disclosure"])
            self.assertEqual(len(res_ok["clone_pairs"]), 1)

            man_bad = d / "man_bad.json"
            man_bad.write_text(json.dumps({
                "sounds": {"cb_bad": {"source": "cc0", "files": ["bad_dc.wav"]}}
            }), encoding="utf-8")
            res_bad = audit_sfx_bank(man_bad, base_dir=d, max_disk_mb=0.001)
            self.assertFalse(res_bad["ok"])
            joined = "\n".join(res_bad["errors"])
            self.assertIn("DC offset", joined)
            self.assertIn("disk footprint", joined)


if __name__ == "__main__":
    unittest.main()
