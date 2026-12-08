"""Autonomous raw media inspector & AI defect detector.

Surfaces defects automatically BEFORE the user ever opens the audition bench:
  * `SILENT`            — dead/empty audio track (peak < 0.01 or RMS < 1e-4)
  * `NEAR_CLIP`         — sustained digital clipping (>= 0.995)
  * `DURATION_SHORT`    — file shorter than expected duration tolerance
  * `MISSING_HITS`      — fewer isolated impacts found than requested in manifest
  * `NON_STEADY_LOOP`   — large front/mid/back RMS drift (> 6 dB) in loop clip
  * `LOW_MID_BODY`      — 300 Hz–6 kHz energy < -12 dB (sounds invisible on small speakers)
  * `POSSIBLE_MUSIC_OR_VOICE_BLEED` — heuristic tonal harmonicity + 3-8 Hz syllable-band
                          envelope modulation warning on dry `no_voice` Foley clips
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from . import DEFAULT_SR
from .audio_io import decode_audio
from .dsp import band_share_db, bp, integrated_lufs, momentary_lufs, to_mono


def detect_hits(
    sig: np.ndarray,
    *,
    max_hits: int = 8,
    min_gap_s: float = 1.2,
    rel_thr: float = 0.22,
    sr: int = DEFAULT_SR,
) -> list[dict[str, float]]:
    """Find isolated high-energy events sorted chronologically with snapped onset time."""
    mono = to_mono(sig)
    win = max(8, int(sr * 0.015))
    env = np.sqrt(np.maximum(0.0, np.convolve(mono * mono, np.ones(win, dtype=np.float32) / win, mode="same")))
    pk = float(env.max()) if len(env) else 0.0
    if pk < 1e-4:
        return []
    work = env.copy()
    gap_n = int(sr * min_gap_s)
    hits: list[dict[str, float]] = []
    for _ in range(max_hits):
        idx = int(np.argmax(work))
        val = float(work[idx])
        if val < pk * rel_thr:
            break
        lo = max(0, idx - int(sr * 0.24))
        rise = np.flatnonzero(env[lo:idx + 1] >= val * 0.35)
        onset_t = (lo + int(rise[0])) / sr if len(rise) else idx / sr
        hits.append({
            "onset_s": round(float(onset_t), 3),
            "peak_s": round(float(idx / sr), 3),
            "rms_db": round(float(20.0 * math.log10(max(val, 1e-6))), 1),
        })
        work[max(0, idx - gap_n):idx + gap_n] = 0.0
    hits.sort(key=lambda h: h["onset_s"])
    return hits


def ascii_envelope(sig: np.ndarray, width: int = 40, floor_span_db: float = 38.0) -> str:
    """Compact single-line ASCII RMS waveform summary."""
    mono = to_mono(sig)
    if len(mono) < width:
        return " " * width
    hop = len(mono) // width
    chars = " .:-=+*#%@"
    vals = [
        20.0 * math.log10(max(float(np.sqrt(np.mean(np.square(mono[i * hop:(i + 1) * hop], dtype=np.float64)))), 1e-6))
        for i in range(width)
    ]
    mx = max(vals)
    return "".join(
        chars[int(np.clip((v - (mx - floor_span_db)) / floor_span_db * (len(chars) - 1), 0, len(chars) - 1))]
        for v in vals
    )


def _tonal_bleed_score(sig: np.ndarray, sr: int = DEFAULT_SR) -> tuple[float, float]:
    """Return `(tonality_1_minus_flatness, speech_mod_ratio)` heuristic in `[0, 1]`.

    Pure dry impacts/noise have high spectral flatness (low tonality). Sustained harmonic
    music pads or singing/shouting voices exhibit persistent narrowband peaks and strong
    3-8 Hz amplitude modulation in the 300-3400 Hz speech formant band.
    """
    mono = to_mono(sig)
    if len(mono) < sr // 2:
        return 0.0, 0.0
    n_fft = 2048
    hop = 1024
    win = np.hanning(n_fft).astype(np.float32)
    flat_vals = []
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    band_mask = (freqs >= 180.0) & (freqs <= 4000.0)
    rms_all = float(np.sqrt(np.mean(mono * mono)))
    if rms_all < 1e-4:
        return 0.0, 0.0
    for i in range(0, len(mono) - n_fft, hop):
        fr = mono[i:i + n_fft]
        if float(np.sqrt(np.mean(fr * fr))) < rms_all * 0.45:
            continue
        mag = np.square(np.abs(np.fft.rfft(fr * win))[band_mask]) + 1e-14
        geo = float(np.exp(np.mean(np.log(mag))))
        arith = float(np.mean(mag))
        flat_vals.append(geo / max(arith, 1e-14))
    tonality = 1.0 - float(np.median(flat_vals)) if flat_vals else 0.0

    # 3-8 Hz syllable-rate envelope modulation in 300-3400 Hz
    sp = bp(mono, 300.0, 3400.0, sr=sr)
    ds = max(1, sr // 100)  # 100 Hz envelope
    n_env = len(sp) // ds
    if n_env < 64:
        return tonality, 0.0
    env = np.sqrt(np.mean(np.square(sp[:n_env * ds].reshape(n_env, ds)), axis=1))
    env = env - np.mean(env)
    ef = np.square(np.abs(np.fft.rfft(env)))
    ef_hz = np.fft.rfftfreq(len(env), ds / float(sr))
    tot_e = float(np.sum(ef[1:])) + 1e-12
    syl_e = float(np.sum(ef[(ef_hz >= 3.0) & (ef_hz <= 8.0)]))
    return round(tonality, 3), round(syl_e / tot_e, 3)


def inspect_clip(
    path: Path,
    *,
    expected_hits: int | None = None,
    expected_dur_s: float | None = None,
    is_loop: bool = False,
    allow_tonal: bool = False,
    no_voice: bool = True,
    sr: int = DEFAULT_SR,
) -> dict[str, Any]:
    """Decode and run full automated defect inspection on a single raw media file."""
    sig = decode_audio(path, sr=sr)
    mono = to_mono(sig)
    dur = float(len(mono) / sr)
    pk = float(np.max(np.abs(mono))) if len(mono) else 0.0
    rms = float(np.sqrt(np.mean(np.square(mono, dtype=np.float64)))) if len(mono) else 0.0
    clipped_samples = int(np.sum(np.abs(mono) >= 0.995))
    lufs = float(integrated_lufs(sig, sr=sr) if is_loop else momentary_lufs(sig, sr=sr))
    b_sub = band_share_db(sig, 20.0, 150.0, sr=sr)
    b_low = band_share_db(sig, 150.0, 300.0, sr=sr)
    b_mid = band_share_db(sig, 300.0, 6000.0, sr=sr)
    b_hi = band_share_db(sig, 6000.0, 18000.0, sr=sr)

    min_gap = 1.05 if (expected_hits and expected_hits >= 5) else 1.35
    hits = [] if is_loop else detect_hits(sig, max_hits=max(8, (expected_hits or 4) + 2), min_gap_s=min_gap, sr=sr)
    tonality, syl_mod = _tonal_bleed_score(sig, sr=sr)

    flags: list[str] = []
    if pk < 0.01 or rms < 1e-4:
        flags.append("SILENT")
    if clipped_samples >= 32:
        flags.append(f"NEAR_CLIP({clipped_samples})")
    if expected_dur_s is not None and dur < expected_dur_s - 0.8:
        flags.append(f"DURATION_SHORT({dur:.1f}s<{expected_dur_s:.1f}s)")
    if not is_loop and expected_hits is not None and expected_hits > 0 and len(hits) < expected_hits:
        flags.append(f"MISSING_HITS({len(hits)}/{expected_hits})")
    if b_mid < -12.0 and not flags:
        flags.append(f"LOW_MID_BODY({b_mid:.1f}dB)")
    if is_loop and dur >= 3.0:
        thirds = np.array_split(mono, 3)
        t_db = [20.0 * math.log10(max(float(np.sqrt(np.mean(t * t))), 1e-6)) for t in thirds]
        drift = max(t_db) - min(t_db)
        if drift > 6.0:
            flags.append(f"NON_STEADY_LOOP(drift={drift:.1f}dB)")
    if no_voice and not allow_tonal and tonality >= 0.94 and syl_mod >= 0.34:
        flags.append(f"POSSIBLE_MUSIC_OR_VOICE_BLEED(ton={tonality:.2f},mod={syl_mod:.2f})")

    return {
        "file": path.name,
        "duration_s": round(dur, 2),
        "channels": 1 if sig.ndim == 1 else int(sig.shape[1]),
        "peak": round(pk, 3),
        "rms": round(rms, 4),
        "lufs": round(lufs, 1),
        "bands_db": {
            "sub_150": round(b_sub, 1),
            "low_150_300": round(b_low, 1),
            "mid_300_6k": round(b_mid, 1),
            "hi_6k": round(b_hi, 1),
        },
        "hits": hits,
        "tonality": tonality,
        "syllable_mod": syl_mod,
        "envelope": ascii_envelope(sig, width=40),
        "flags": flags,
    }


def build_contact_sheet(video_paths: list[Path], out_jpg: Path, *, cols: int = 5, tile_w: int = 240, tile_h: int = 135, frac: float = 0.25) -> Path:
    """Create a JPEG thumbnail grid for quick multimodal visual verification of Foley scenes."""
    import cv2  # optional dependency

    tiles = []
    for p in video_paths:
        cap = cv2.VideoCapture(str(p))
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(nf * frac)))
        ok, fr = cap.read()
        cap.release()
        tile = cv2.resize(fr, (tile_w, tile_h)) if ok else np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
        cv2.putText(tile, p.stem, (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 255), 2)
        tiles.append(tile)
    if not tiles:
        raise ValueError("No video files provided for contact sheet")
    while len(tiles) % cols:
        tiles.append(np.zeros((tile_h, tile_w, 3), dtype=np.uint8))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_jpg), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 84])
    return out_jpg
