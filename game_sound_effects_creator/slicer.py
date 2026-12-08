"""Manifest-driven batch slicer, seamless loop builder, and BS.1770 masterer."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from . import DEFAULT_SR
from .analyzer import detect_hits, inspect_clip
from .audio_io import decode_audio, encode_m4a
from .dsp import (
    balance_lows, bp, brown_noise, ensure_stereo, fade, integrated_lufs,
    loop_seam_delta_db, momentary_lufs, normalize_loudness, pitch, snap_onset,
    tighten, tile_seamless_loop, to_mono,
)

HOT_ONESHOT_LUFS = -14.0
HOT_HERO_LUFS = -11.5
HOT_LOOP_LUFS = -18.0
HEAD_TIGHT_CLASSES = {"impact", "heavy", "ui_click", "release"}


def _cut(sig: np.ndarray, t0: float, t1: float, *, fi_s: float = 0.002, fo_s: float = 0.12, sr: int = DEFAULT_SR) -> np.ndarray:
    i0 = max(0, int(round(t0 * sr)))
    i1 = min(len(sig), int(round(t1 * sr)))
    seg = sig[i0:i1].copy()
    dur = len(seg) / sr
    return fade(seg, in_s=min(fi_s, dur * 0.15), out_s=min(fo_s, max(0.015, dur * 0.28)), sr=sr)


def process_one_task(
    task: dict[str, Any],
    raw_path: Path,
    out_dir: Path,
    *,
    role_lufs: float,
    source_tag: str = "ai_sfx",
    allow_pitch_fill: bool = False,
    sr: int = DEFAULT_SR,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Slice/tile and encode one manifest task. Returns `(manifest_entry, report_meta)`."""
    key = str(task["id"])
    cat = str(task.get("category") or task.get("cat") or "combat")
    is_loop = bool(task.get("loop", False))
    qa_class = str(task.get("qa_class") or ("loop" if is_loop else "texture"))
    label = str(task.get("label") or key)
    stereo = bool(task.get("stereo", is_loop or qa_class == "hero" or cat in ("ui", "map", "ambience")))
    pitch_var = float(task.get("pitch_var", 0.04 if qa_class in ("impact", "heavy") else 0.02))
    spatial = bool(task.get("spatial", cat == "combat" and qa_class != "hero"))

    insp = inspect_clip(
        raw_path,
        expected_hits=None if is_loop else int(task.get("hits", 1)),
        is_loop=is_loop,
        allow_tonal=bool(task.get("allow_tonal", qa_class == "hero")),
        no_voice=bool(task.get("no_voice", True)),
        sr=sr,
    )
    sig = decode_audio(raw_path, sr=sr)
    dur_raw = len(sig) / sr

    if is_loop:
        target_s = float(task.get("loop_s", 36.0))
        trim_h = float(task.get("trim_head_s", 0.45))
        trim_t = float(task.get("trim_tail_s", 0.45))
        # Auto-optimize loop wrap offset if a wind gust lands right on the 50 ms seam window
        best_loop = None
        for dh in (0.0, 0.45, 0.90, 1.40, 2.00):
            cand_h = trim_h + dh
            if cand_h >= max(0.5, dur_raw - trim_t - 2.0):
                break
            lsig, l_s, l_e = tile_seamless_loop(sig, target_s=target_s, trim_head_s=cand_h, trim_tail_s=trim_t, sr=sr)
            sd_pre = loop_seam_delta_db(lsig, l_s, l_e, sr=sr)
            if best_loop is None or sd_pre < best_loop[0]:
                best_loop = (sd_pre, cand_h, lsig, l_s, l_e)
            if sd_pre <= 1.5:
                break
        assert best_loop is not None
        _sd_pre, trim_h, loop_sig, ls, le = best_loop
        rumble_mix = float(task.get("ground_glue", 0.0))
        if rumble_mix > 0.0:
            rn = ensure_stereo(bp(brown_noise(abs(hash(key)) % 2**31, len(loop_sig)), 60.0, 260.0, sr=sr))
            s_rms = float(np.sqrt(np.mean(np.square(loop_sig, dtype=np.float64))))
            r_rms = float(np.sqrt(np.mean(np.square(rn, dtype=np.float64))))
            loop_sig = loop_sig + rn * (s_rms / max(r_rms, 1e-6) * rumble_mix)
        norm = normalize_loudness(loop_sig, HOT_LOOP_LUFS, loop=True, sr=sr)
        lv = integrated_lufs(norm, sr=sr)
        rel = f"{cat}/{key}.m4a"
        enc = encode_m4a(norm, out_dir / rel, sr=sr, mono=False, bitrate=int(task.get("bitrate", 112000)), fade_in_ms=0.0, fade_out_ms=0.0)
        dec = decode_audio(out_dir / rel, sr=sr)
        seam_db = loop_seam_delta_db(dec, ls, min(le, len(dec) / sr - 0.02), sr=sr)
        dec_lv = integrated_lufs(dec, sr=sr)
        entry = {
            "category": cat,
            "duration": round(float(enc["duration"]), 4),
            "files": [rel],
            "gain": round(10.0 ** ((role_lufs - dec_lv) / 20.0), 3),
            "label": label,
            "loop": True,
            "loopEnd": round(min(le, float(enc["duration"]) - 0.12), 5),
            "loopStart": round(ls, 5),
            "lufs": round(dec_lv, 1),
            "source": source_tag,
        }
        return entry, {"slices": [[trim_h, round(dur_raw - trim_t, 3)]], "seam_delta_db": round(seam_db, 2), "flags": insp["flags"]}

    # One-shot / multi-hit extraction
    want_n = int(task.get("hits", 1))
    max_clip_s = float(task.get("max_clip_s", 1.8 if qa_class in ("impact", "heavy") else 2.2))
    lead_in_s = float(task.get("lead_in_s", 0.0))
    do_tighten = bool(task.get("tighten_head", qa_class in HEAD_TIGHT_CLASSES and lead_in_s == 0.0))
    tighten_rel = float(task.get("tighten_rel", 0.40))
    do_bal = bool(task.get("balance_lows", qa_class in ("impact", "heavy")))
    mid_target = float(task.get("mid_target_db", -7.0))
    fo_s = float(task.get("fade_out_s", 0.14))

    explicit = task.get("windows")
    clips: list[np.ndarray] = []
    slice_coords: list[list[float]] = []

    if explicit:
        for w0, w1 in explicit:
            t0 = float(w0)
            if do_tighten:
                t0 = snap_onset(sig, t0, back_s=0.18, fwd_s=0.22, rel=tighten_rel, sr=sr)
            t1 = min(dur_raw, float(w1))
            clips.append(_cut(sig, t0, t1, fi_s=0.001 if do_tighten else 0.012, fo_s=fo_s, sr=sr))
            slice_coords.append([round(t0, 3), round(t1, 3)])
    elif bool(task.get("continuous_slices", False)):
        step = max(0.5, (dur_raw - 1.0) / max(1, want_n))
        for i in range(want_n):
            t0 = 0.5 + i * step
            t1 = min(dur_raw - 0.1, t0 + max_clip_s)
            clips.append(_cut(sig, t0, t1, fi_s=0.05, fo_s=max(0.14, fo_s), sr=sr))
            slice_coords.append([round(t0, 3), round(t1, 3)])
    else:
        min_gap = 1.05 if want_n >= 5 else 1.35
        found = detect_hits(sig, max_hits=max(want_n, 1), min_gap_s=min_gap, rel_thr=0.20, sr=sr)
        if not found:
            found = [{"onset_s": 0.0, "peak_s": 0.1, "rms_db": -60.0}]
        for i, h in enumerate(found[:want_n]):
            raw_t0 = max(0.0, h["onset_s"] - lead_in_s)
            t0 = snap_onset(sig, h["onset_s"], back_s=0.16, fwd_s=0.20, rel=tighten_rel, sr=sr) if do_tighten else raw_t0
            nxt_t = (found[i + 1]["onset_s"] - 0.10) if i + 1 < len(found) else dur_raw
            t1 = min(dur_raw, nxt_t, t0 + max_clip_s)
            if t1 <= t0 + 0.08:
                t1 = min(dur_raw, t0 + 0.25)
            clips.append(_cut(sig, t0, t1, fi_s=0.001 if do_tighten else 0.010, fo_s=fo_s, sr=sr))
            slice_coords.append([round(t0, 3), round(t1, 3)])

    pitch_filled = False
    if allow_pitch_fill and len(clips) < want_n and clips:
        rates = (0.96, 1.045, 0.935, 1.07)
        base_c = clips[0]
        k = 0
        while len(clips) < want_n:
            clips.append(pitch(base_c, rates[k % len(rates)]))
            slice_coords.append(list(slice_coords[0]))
            k += 1
        pitch_filled = True

    hot_target = float(task.get("hot_lufs", HOT_HERO_LUFS if qa_class == "hero" else HOT_ONESHOT_LUFS))
    proc = []
    for c in clips:
        s = balance_lows(c, mid_target, sr=sr) if do_bal else c.copy()
        if do_tighten:
            s = tighten(s, head=True, rel=tighten_rel, tail_db=-52.0, post_ms=18.0, sr=sr)
        s = ensure_stereo(s) if stereo else to_mono(s)
        proc.append(normalize_loudness(s, hot_target, sr=sr))

    levels = [momentary_lufs(h, sr=sr) for h in proc]
    common = min(levels)
    files = [f"{cat}/{key}.m4a"] if len(proc) == 1 else [f"{cat}/{key}_{i + 1}.m4a" for i in range(len(proc))]
    bitrate = int(task.get("bitrate", 128000 if stereo else 96000))
    dur_max = 0.0
    dec_lvs = []
    for rel, s, lv in zip(files, proc, levels):
        scaled = s * (10.0 ** ((common - lv) / 20.0))
        st = encode_m4a(scaled, out_dir / rel, sr=sr, mono=not stereo, bitrate=bitrate, fade_in_ms=1.0, fade_out_ms=12.0)
        dur_max = max(dur_max, float(st["duration"]))
        dec_lvs.append(momentary_lufs(decode_audio(out_dir / rel, sr=sr), sr=sr))

    mean_lv = float(np.mean(dec_lvs))
    entry = {
        "category": cat,
        "duration": round(dur_max, 4),
        "files": files,
        "gain": round(10.0 ** ((role_lufs - mean_lv) / 20.0), 3),
        "label": label,
        "loop": False,
        "lufs": round(min(dec_lvs), 1),
        "pitchVar": pitch_var,
        "source": source_tag,
        "spatial": spatial,
    }
    flags = list(insp["flags"])
    if pitch_filled:
        flags.append("PITCH_FILLED_VARIANTS")
    return entry, {"slices": slice_coords, "flags": flags}


def batch_slice(
    tasks: list[dict[str, Any]],
    raw_dir: Path,
    out_dir: Path,
    *,
    baseline_manifest: Path | None = None,
    baseline_dir: Path | None = None,
    default_role_lufs: float = -16.0,
    allow_pitch_fill: bool = False,
    run_summary: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Slice all tasks that have a matching file in `raw_dir` and write `manifest.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base_sounds: dict[str, Any] = {}
    if baseline_manifest and baseline_manifest.is_file():
        base_sounds = json.loads(baseline_manifest.read_text(encoding="utf-8")).get("sounds", {})

    def _baseline_eff(k: str) -> float | None:
        if k not in base_sounds or not baseline_dir:
            return None
        e = base_sounds[k]
        is_l = bool(e.get("loop"))
        vals = []
        for rel in e.get("files", []):
            p = baseline_dir / rel
            if p.is_file():
                s = decode_audio(p)
                vals.append(integrated_lufs(s) if is_l else momentary_lufs(s))
        if not vals:
            return None
        return float(np.mean(vals)) + 20.0 * math.log10(float(e.get("gain", 1.0)))

    sounds: dict[str, Any] = {}
    reports: dict[str, Any] = {}
    for t in tasks:
        k = str(t["id"])
        raw_path = None
        for ext in (".mp4", ".wav", ".m4a", ".mp3", ".flac", ".ogg"):
            cand = raw_dir / f"{k}{ext}"
            if cand.is_file():
                raw_path = cand
                break
        if raw_path is None:
            continue
        role = float(t["role_lufs"]) if "role_lufs" in t else (_baseline_eff(k) or default_role_lufs)
        src_tag = str(t.get("source") or "ai_sfx")
        if run_summary and k in run_summary and run_summary[k].get("model"):
            m = str(run_summary[k]["model"])
            src_tag = "omni-1.2" if "1.2" in m else ("omni-1.1" if "1.1" in m else m)
        ent, rep = process_one_task(t, raw_path, out_dir, role_lufs=role, source_tag=src_tag, allow_pitch_fill=allow_pitch_fill)
        sounds[k] = ent
        reports[k] = rep

    manifest = {"version": 1, "sounds": sounds}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_dir / "slice_report.json").write_text(json.dumps(reports, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest, reports
