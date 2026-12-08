"""Objective fail-closed CI quality gate for shipped SFX banks."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from . import DEFAULT_SR, SHIPPED_REAL_SOURCES
from .audio_io import check_mp4_header, decode_audio
from .dsp import band_share_db, integrated_lufs, loop_seam_delta_db, momentary_lufs, onset_ms

DEFAULT_THRESHOLDS = {
    "onset_max_ms": 20.0,
    "mid_share_min_db": -9.0,
    "variant_spread_max_lu": 1.5,
    "role_tolerance_lu": 1.5,
    "loop_min_s": 30.0,
    "seam_delta_max_db": 2.5,
    "min_variants": {"impact": 4, "release": 4, "light": 6},
}


def measure_manifest(manifest_path: Path, base_dir: Path | None = None, *, sr: int = DEFAULT_SR) -> dict[str, dict[str, Any]]:
    """Decode every file listed in `manifest.json` and return per-key metrics."""
    manifest_path = Path(manifest_path)
    root = Path(base_dir) if base_dir else manifest_path.parent
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    sounds = data.get("sounds", data)
    out: dict[str, dict[str, Any]] = {}
    for key, ent in sorted(sounds.items()):
        files = ent.get("files") or ([ent["file"]] if "file" in ent else [])
        is_loop = bool(ent.get("loop", False))
        lufs_vals, onsets, mids, durs = [], [], [], []
        seam_db = None
        for rel in files:
            p = root / rel
            sig = decode_audio(p, sr=sr)
            lufs_vals.append(integrated_lufs(sig, sr=sr) if is_loop else momentary_lufs(sig, sr=sr))
            onsets.append(onset_ms(sig, sr=sr))
            mids.append(band_share_db(sig, 300.0, 6000.0, sr=sr))
            durs.append(len(sig) / sr)
            if is_loop:
                ls = float(ent.get("loopStart", 0.0))
                le = float(ent.get("loopEnd", len(sig) / sr))
                seam_db = round(loop_seam_delta_db(sig, ls, min(le, len(sig) / sr - 0.02), sr=sr), 2)
        gain = float(ent.get("gain", 1.0))
        gain_db = 20.0 * math.log10(max(gain, 1e-6))
        period = (float(ent.get("loopEnd", 0.0)) - float(ent.get("loopStart", 0.0))) if is_loop else None
        out[key] = {
            "category": str(ent.get("category", "sfx")),
            "source": str(ent.get("source", "")),
            "n": len(files),
            "loop": is_loop,
            "period_s": round(period, 2) if period is not None else None,
            "duration_max_s": round(max(durs), 2) if durs else 0.0,
            "effective_lufs": round((sum(lufs_vals) / len(lufs_vals)) + gain_db, 1) if lufs_vals else -70.0,
            "variant_spread_lu": round(max(lufs_vals) - min(lufs_vals), 1) if lufs_vals else 0.0,
            "onset_max_ms": round(max(onsets), 1) if onsets else 0.0,
            "mid_min_db": round(min(mids), 1) if mids else -99.0,
            "seam_delta_db": seam_db,
        }
    return out


def validate_bank(
    manifest_path: Path,
    *,
    base_dir: Path | None = None,
    specs: dict[str, dict[str, Any]] | None = None,
    no_voice: bool = True,
    allowed_sources: tuple[str, ...] = SHIPPED_REAL_SOURCES,
    thresholds: dict[str, Any] | None = None,
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Run fail-closed CI assertions against a shipped SFX manifest."""
    th = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        th.update(thresholds)
    root = Path(base_dir) if base_dir else Path(manifest_path).parent
    raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    sounds = raw.get("sounds", raw)
    errs: list[str] = []

    if no_voice:
        for k in sorted(sounds):
            if k.startswith(("cb_voice", "voice_")):
                errs.append(f"{k}: forbidden human-voice key under no_voice policy")

    for k, ent in sorted(sounds.items()):
        files = ent.get("files") or []
        if not files:
            errs.append(f"{k}: empty files list")
            continue
        for rel in files:
            p = root / rel
            if not p.is_file():
                errs.append(f"{k}: missing file {rel}")
            elif p.suffix.lower() in (".m4a", ".mp4") and not check_mp4_header(p):
                errs.append(f"{k}: invalid ISO MP4 header in {rel}")

    if errs:
        return errs, {}

    metrics = measure_manifest(manifest_path, root)
    check_keys = sorted(specs.keys()) if specs else sorted(metrics.keys())
    for k in check_keys:
        if k not in metrics:
            errs.append(f"{k}: missing from manifest")
            continue
        m = metrics[k]
        sp = (specs or {}).get(k, {})
        qa_class = str(sp.get("qa_class") or ("loop" if m["loop"] else ""))
        require_real = bool(sp.get("require_real", specs is not None))
        if require_real and m["source"] not in allowed_sources:
            errs.append(f"{k}: source '{m['source']}' not in {allowed_sources}")
        if m["variant_spread_lu"] > float(th["variant_spread_max_lu"]):
            errs.append(f"{k}: variant spread {m['variant_spread_lu']:.1f} LU > {th['variant_spread_max_lu']}")
        if "role_lufs" in sp and abs(m["effective_lufs"] - float(sp["role_lufs"])) > float(th["role_tolerance_lu"]):
            errs.append(f"{k}: effective {m['effective_lufs']:.1f} LUFS off role {sp['role_lufs']} by > {th['role_tolerance_lu']}")
        min_v = int(sp.get("min_variants", th["min_variants"].get(qa_class, 1)))
        if m["n"] < min_v:
            errs.append(f"{k}: {m['n']} variants < required {min_v}")
        if qa_class in ("impact", "heavy", "ui_click"):
            if m["onset_max_ms"] > float(th["onset_max_ms"]):
                errs.append(f"{k}: onset {m['onset_max_ms']:.0f} ms > {th['onset_max_ms']:.0f} ms")
        if qa_class in ("impact", "heavy"):
            if m["mid_min_db"] < float(th["mid_share_min_db"]):
                errs.append(f"{k}: 300Hz-6kHz share {m['mid_min_db']:.1f} dB < {th['mid_share_min_db']} dB")
        if m["loop"]:
            if m["period_s"] is None or m["period_s"] < float(th["loop_min_s"]):
                errs.append(f"{k}: loop period {m['period_s']}s < {th['loop_min_s']}s")
            if m["seam_delta_db"] is not None and m["seam_delta_db"] > float(th["seam_delta_max_db"]):
                errs.append(f"{k}: loop seam jump {m['seam_delta_db']:.2f} dB > {th['seam_delta_max_db']} dB")
    return errs, metrics


def format_markdown_table(
    new_metrics: dict[str, dict[str, Any]],
    old_metrics: dict[str, dict[str, Any]] | None = None,
    flags_map: dict[str, list[str]] | None = None,
) -> str:
    """Format a compact Markdown metrics (or Old → New diff) table."""
    has_old = bool(old_metrics)
    lines = [
        "| Cat | Key | Source | n | Dur(s) | Eff LUFS | Spread | Onset(ms) | Mid 300–6k(dB) | Seam Δ | AI Flags |"
        if not has_old else
        "| Cat | Key | Old → New Src | n | Dur(s) | Old → New LUFS | Spread | Old → New Onset | Old → New Mid | Seam Δ | AI Flags |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    order = sorted(new_metrics, key=lambda k: (new_metrics[k]["category"], k))
    for k in order:
        b = new_metrics[k]
        a = (old_metrics or {}).get(k)
        seam = f"{b['seam_delta_db']:.2f}dB" if b["seam_delta_db"] is not None else "—"
        fl = ", ".join((flags_map or {}).get(k, [])) or "OK"
        if has_old and a:
            lines.append(
                f"| {b['category']} | `{k}` | `{a['source']}` → `{b['source']}` | {b['n']} | {b['duration_max_s']:.2f} | "
                f"{a['effective_lufs']:.1f} → {b['effective_lufs']:.1f} | {b['variant_spread_lu']:.1f} | "
                f"{a['onset_max_ms']:.0f} → {b['onset_max_ms']:.0f} | {a['mid_min_db']:.1f} → {b['mid_min_db']:.1f} | {seam} | {fl} |"
            )
        else:
            lines.append(
                f"| {b['category']} | `{k}` | `{b['source']}` | {b['n']} | {b['duration_max_s']:.2f} | "
                f"{b['effective_lufs']:.1f} | {b['variant_spread_lu']:.1f} | {b['onset_max_ms']:.0f} | "
                f"{b['mid_min_db']:.1f} | {seam} | {fl} |"
            )
    return "\n".join(lines) + "\n"
