"""Deterministic audio DSP & ITU-R BS.1770-4 K-weighted loudness primitives.

All level and spectral adjustments use smooth continuous formulas (zero abrupt
piecewise jumps) so variants stay natural across speakers and headphones.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import butter, lfilter, resample_poly, sosfilt

from . import DEFAULT_SR

PEAK_CEILING = 0.88      # -1.1 dBFS leaves headroom for AAC decode overshoot
MOMENTARY_WIN_S = 0.40


def to_mono(sig: np.ndarray) -> np.ndarray:
    x = np.asarray(sig, dtype=np.float32)
    return x if x.ndim == 1 else x.mean(axis=1).astype(np.float32)


def ensure_stereo(sig: np.ndarray) -> np.ndarray:
    x = np.asarray(sig, dtype=np.float32)
    if x.ndim == 1:
        return np.stack([x, x], axis=1)
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2].astype(np.float32)


def hp(sig: np.ndarray, hz: float, sr: int = DEFAULT_SR, order: int = 2) -> np.ndarray:
    if hz <= 0.0:
        return np.asarray(sig, dtype=np.float32)
    sos = butter(order, min(hz / (sr * 0.5), 0.98), btype="highpass", output="sos")
    return sosfilt(sos, sig, axis=0).astype(np.float32)


def lp(sig: np.ndarray, hz: float, sr: int = DEFAULT_SR, order: int = 2) -> np.ndarray:
    if hz <= 0.0 or hz >= sr * 0.49:
        return np.asarray(sig, dtype=np.float32)
    sos = butter(order, hz / (sr * 0.5), btype="lowpass", output="sos")
    return sosfilt(sos, sig, axis=0).astype(np.float32)


def bp(sig: np.ndarray, lo_hz: float, hi_hz: float, sr: int = DEFAULT_SR, order: int = 2) -> np.ndarray:
    lo = max(1e-4, lo_hz / (sr * 0.5))
    hi = min(0.98, hi_hz / (sr * 0.5))
    sos = butter(order, [lo, hi], btype="bandpass", output="sos")
    return sosfilt(sos, sig, axis=0).astype(np.float32)


def _biquad_shelf(f0: float, gain_db: float, q: float, sr: int) -> tuple[np.ndarray, np.ndarray]:
    a_ = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * f0 / sr
    alpha = math.sin(w0) / (2.0 * q)
    cw = math.cos(w0)
    sq = 2.0 * math.sqrt(a_) * alpha
    b = np.array([
        a_ * ((a_ + 1) + (a_ - 1) * cw + sq),
        -2 * a_ * ((a_ - 1) + (a_ + 1) * cw),
        a_ * ((a_ + 1) + (a_ - 1) * cw - sq),
    ])
    a = np.array([
        (a_ + 1) - (a_ - 1) * cw + sq,
        2 * ((a_ - 1) - (a_ + 1) * cw),
        (a_ + 1) - (a_ - 1) * cw - sq,
    ])
    return b / a[0], a / a[0]


def k_weight(sig: np.ndarray, sr: int = DEFAULT_SR) -> np.ndarray:
    """Apply ITU-R BS.1770-4 K-weighting (head high-shelf + RLB high-pass)."""
    b_sh, a_sh = _biquad_shelf(1681.97, 4.0, 0.7071, sr)
    y = lfilter(b_sh, a_sh, np.asarray(sig, dtype=np.float64), axis=0)
    sos_hp = butter(2, 38.135 / (sr * 0.5), btype="highpass", output="sos")
    return sosfilt(sos_hp, y, axis=0).astype(np.float32)


def _channel_sum_power(kw: np.ndarray) -> np.ndarray:
    if kw.ndim == 1:
        return np.square(kw, dtype=np.float64)
    return np.sum(np.square(kw, dtype=np.float64), axis=1)


def integrated_lufs(sig: np.ndarray, sr: int = DEFAULT_SR) -> float:
    """Gated ITU-R BS.1770-4 integrated LUFS for loops and continuous tracks."""
    kw = k_weight(sig, sr=sr)
    pw = _channel_sum_power(kw)
    block = int(sr * 0.4)
    hop = max(1, int(sr * 0.1))
    if len(pw) < block:
        mean_p = float(np.mean(pw)) if len(pw) else 0.0
        return -70.0 if mean_p <= 1e-12 else -0.691 + 10.0 * math.log10(mean_p)
    cs = np.concatenate([[0.0], np.cumsum(pw)])
    starts = np.arange(0, len(pw) - block + 1, hop)
    blk_p = (cs[starts + block] - cs[starts]) / block
    blk_l = np.where(blk_p > 1e-12, -0.691 + 10.0 * np.log10(np.maximum(blk_p, 1e-12)), -120.0)
    abs_mask = blk_l > -70.0
    if not np.any(abs_mask):
        return -70.0
    ungated = -0.691 + 10.0 * math.log10(float(np.mean(blk_p[abs_mask])))
    rel_mask = abs_mask & (blk_l > ungated - 10.0)
    final_p = float(np.mean(blk_p[rel_mask])) if np.any(rel_mask) else float(np.mean(blk_p[abs_mask]))
    return -70.0 if final_p <= 1e-12 else -0.691 + 10.0 * math.log10(final_p)


def momentary_lufs(sig: np.ndarray, sr: int = DEFAULT_SR, win_s: float = MOMENTARY_WIN_S) -> float:
    """Peak 400 ms K-weighted momentary LUFS (ideal loudness metric for short one-shots)."""
    kw = k_weight(sig, sr=sr)
    pw = _channel_sum_power(kw)
    win = max(1, int(sr * win_s))
    if len(pw) <= win:
        mp = float(np.mean(pw)) if len(pw) else 0.0
    else:
        cs = np.concatenate([[0.0], np.cumsum(pw)])
        mp = float(np.max((cs[win:] - cs[:-win]) / win))
    return -70.0 if mp <= 1e-12 else -0.691 + 10.0 * math.log10(mp)


def onset_ms(sig: np.ndarray, sr: int = DEFAULT_SR, rel: float = 0.5) -> float:
    """Time (ms) from file start to first sample where 4 ms RMS envelope hits `rel * peak`."""
    mono = to_mono(sig)
    if len(mono) == 0:
        return 0.0
    win = max(4, int(sr * 0.004))
    env = np.sqrt(np.maximum(0.0, np.convolve(mono * mono, np.ones(win, dtype=np.float32) / win, mode="same")))
    pk = float(env.max())
    if pk < 1e-6:
        return float(len(mono) / sr * 1000.0)
    idx = int(np.flatnonzero(env >= pk * rel)[0])
    return float(idx / sr * 1000.0)


def band_share_db(sig: np.ndarray, lo_hz: float, hi_hz: float, sr: int = DEFAULT_SR) -> float:
    """Energy share (dB <= 0) of band `[lo_hz, hi_hz]` relative to broadband signal power."""
    mono = to_mono(sig).astype(np.float64)
    total = float(np.mean(mono * mono))
    if total <= 1e-14:
        return -99.0
    if lo_hz <= 20.0:
        band = lp(mono.astype(np.float32), hi_hz, sr=sr)
    elif hi_hz >= sr * 0.48:
        band = hp(mono.astype(np.float32), lo_hz, sr=sr)
    else:
        band = bp(mono.astype(np.float32), lo_hz, hi_hz, sr=sr)
    bp_pow = float(np.mean(np.square(band, dtype=np.float64)))
    return float(10.0 * math.log10(max(bp_pow, 1e-16) / total))


def true_peak_dbtp(sig: np.ndarray, oversample: int = 4) -> float:
    """4x polyphase oversampled True Peak in dBTP (catches inter-sample clipping)."""
    x = np.asarray(sig, dtype=np.float64)
    if x.size == 0:
        return -120.0
    up = resample_poly(x, oversample, 1, axis=0)
    pk = float(np.max(np.abs(up)))
    return -120.0 if pk <= 1e-12 else float(20.0 * math.log10(pk))


def dc_offset_abs(sig: np.ndarray) -> float:
    """Maximum absolute per-channel DC offset (values > 0.015 cause click pops on trigger/stop)."""
    x = np.asarray(sig, dtype=np.float64)
    if x.size == 0:
        return 0.0
    if x.ndim == 1:
        return abs(float(np.mean(x)))
    return float(np.max(np.abs(np.mean(x, axis=0))))


def fade(sig: np.ndarray, *, in_s: float = 0.002, out_s: float = 0.08, sr: int = DEFAULT_SR) -> np.ndarray:
    x = np.asarray(sig, dtype=np.float32).copy()
    n = len(x)
    fi = min(int(round(in_s * sr)), n // 2)
    fo = min(int(round(out_s * sr)), n // 2)
    if fi > 0:
        r = np.linspace(0.0, 1.0, fi, dtype=np.float32)
        x[:fi] *= r if x.ndim == 1 else r[:, None]
    if fo > 0:
        r = np.linspace(1.0, 0.0, fo, dtype=np.float32)
        x[-fo:] *= r if x.ndim == 1 else r[:, None]
    return x


def snap_onset(
    sig: np.ndarray,
    approx_s: float,
    *,
    back_s: float = 0.25,
    fwd_s: float = 0.25,
    rel: float = 0.38,
    pre_ms: float = 2.0,
    sr: int = DEFAULT_SR,
) -> float:
    """Snap an approximate timestamp tightly to `pre_ms` before its sharp rising transient."""
    mono = to_mono(sig)
    lo = max(0, int((approx_s - back_s) * sr))
    hi = min(len(mono), int((approx_s + fwd_s) * sr))
    sub = mono[lo:hi]
    if len(sub) < 32:
        return max(0.0, approx_s)
    win = max(4, int(sr * 0.004))
    env = np.sqrt(np.maximum(0.0, np.convolve(sub * sub, np.ones(win, dtype=np.float32) / win, mode="same")))
    pk = float(env.max())
    if pk < 1e-6:
        return max(0.0, approx_s)
    hits = np.flatnonzero(env >= pk * rel)
    if len(hits) == 0:
        return max(0.0, approx_s)
    idx = lo + int(hits[0]) - int(sr * pre_ms / 1000.0)
    return max(0.0, idx / sr)


def tighten(
    sig: np.ndarray,
    *,
    head: bool = True,
    rel: float = 0.35,
    pre_ms: float = 2.0,
    tail_db: float = -52.0,
    post_ms: float = 20.0,
    sr: int = DEFAULT_SR,
) -> np.ndarray:
    """Trim leading dead air before transient and silent tail below `tail_db`."""
    x = np.asarray(sig, dtype=np.float32)
    mono = to_mono(x)
    win = max(4, int(sr * 0.004))
    env = np.sqrt(np.maximum(0.0, np.convolve(mono * mono, np.ones(win, dtype=np.float32) / win, mode="same")))
    pk = float(env.max())
    if pk < 1e-6:
        return x.copy()
    i0 = 0
    if head:
        hits = np.flatnonzero(env >= pk * rel)
        if len(hits):
            i0 = max(0, int(hits[0]) - int(sr * pre_ms / 1000.0))
    thr_tail = pk * (10.0 ** (tail_db / 20.0))
    t_hits = np.flatnonzero(env[i0:] >= thr_tail)
    i1 = min(len(x), i0 + int(t_hits[-1]) + int(sr * post_ms / 1000.0)) if len(t_hits) else len(x)
    if i1 <= i0 + 64:
        return x[i0:].copy()
    return x[i0:i1].copy()


def balance_lows(
    sig: np.ndarray,
    target_mid_db: float = -7.0,
    *,
    split_hz: float = 300.0,
    max_cut_db: float = 12.0,
    sr: int = DEFAULT_SR,
) -> np.ndarray:
    """Continuously attenuate sub-`split_hz` band so 300 Hz–6 kHz stays audible on small speakers."""
    x = np.asarray(sig, dtype=np.float32)
    cur = band_share_db(x, 300.0, 6000.0, sr=sr)
    if cur >= target_mid_db:
        return x.copy()
    low = lp(x, split_hz, sr=sr)
    hi = x - low
    # Closed-form continuous low attenuation solved via binary search on [0, max_cut_db]
    lo_g, hi_g = 0.0, max_cut_db
    for _ in range(14):
        mid_g = 0.5 * (lo_g + hi_g)
        cand = hi + low * (10.0 ** (-mid_g / 20.0))
        if band_share_db(cand, 300.0, 6000.0, sr=sr) < target_mid_db:
            lo_g = mid_g
        else:
            hi_g = mid_g
    return (hi + low * (10.0 ** (-hi_g / 20.0))).astype(np.float32)


def normalize_loudness(
    sig: np.ndarray,
    target_lufs: float,
    *,
    loop: bool = False,
    peak_ceiling: float = PEAK_CEILING,
    sr: int = DEFAULT_SR,
) -> np.ndarray:
    """Pure linear gain normalization to `target_lufs`, capped safely at `peak_ceiling`."""
    x = np.asarray(sig, dtype=np.float32)
    pk = float(np.max(np.abs(x)))
    if pk < 1e-6:
        return x.copy()
    cur = integrated_lufs(x, sr=sr) if loop else momentary_lufs(x, sr=sr)
    gain = 10.0 ** ((target_lufs - cur) / 20.0)
    max_gain = peak_ceiling / pk
    return (x * min(gain, max_gain)).astype(np.float32)


def pitch(sig: np.ndarray, rate: float) -> np.ndarray:
    """Resample playback speed by `rate` (e.g. 0.96 lowers pitch ~0.7 semitones)."""
    if abs(rate - 1.0) < 1e-4:
        return np.asarray(sig, dtype=np.float32).copy()
    up = 1000
    down = max(100, int(round(1000 * rate)))
    g = math.gcd(up, down)
    return resample_poly(np.asarray(sig, dtype=np.float32), up // g, down // g, axis=0).astype(np.float32)


def crossfade_concat(chunks: list[np.ndarray], xfade_s: float = 1.6, sr: int = DEFAULT_SR) -> np.ndarray:
    """Equal-power cosine crossfade concatenation of stereo or mono arrays."""
    if not chunks:
        raise ValueError("chunks cannot be empty")
    out = np.asarray(chunks[0], dtype=np.float32).copy()
    for nxt in chunks[1:]:
        b = np.asarray(nxt, dtype=np.float32)
        xf = min(int(round(xfade_s * sr)), len(out) // 2, len(b) // 2)
        if xf <= 0:
            out = np.concatenate([out, b], axis=0)
            continue
        t = np.linspace(0.0, math.pi * 0.5, xf, dtype=np.float32)
        wa, wb = np.cos(t), np.sin(t)
        if out.ndim == 2:
            wa, wb = wa[:, None], wb[:, None]
        blend = out[-xf:] * wa + b[:xf] * wb
        out = np.concatenate([out[:-xf], blend, b[xf:]], axis=0)
    return out


def tile_seamless_loop(
    sig: np.ndarray,
    *,
    target_s: float = 36.0,
    trim_head_s: float = 0.45,
    trim_tail_s: float = 0.45,
    xfade_tile_s: float = 1.8,
    xfade_wrap_s: float = 2.5,
    pad_s: float = 0.14,
    rates: tuple[float, ...] = (1.0, 0.974, 1.026, 0.988, 1.014),
    sr: int = DEFAULT_SR,
) -> tuple[np.ndarray, float, float]:
    """Build a click-free stereo seamless loop >= `target_s` with AAC priming padding."""
    st = ensure_stereo(sig)
    dur = len(st) / sr
    i0 = min(int(trim_head_s * sr), max(0, len(st) // 6))
    i1 = max(i0 + int(sr * 1.0), len(st) - int(trim_tail_s * sr)) if dur > 2.0 else len(st)
    core = st[i0:i1].copy()

    xf_wrap = min(xfade_wrap_s, target_s * 0.2, len(core) / sr * 0.4)
    need_n = int(round((target_s + xf_wrap) * sr))
    chunks = [core]
    approx = len(core)
    k = 1
    xf_t = min(xfade_tile_s, len(core) / sr * 0.32)
    while approx < need_n + int(xf_t * sr):
        c = pitch(core, rates[k % len(rates)])
        chunks.append(c)
        approx += max(1, len(c) - int(xf_t * sr))
        k += 1
    raw = crossfade_concat(chunks, xfade_s=xf_t, sr=sr)[:need_n].copy()

    # Circular wrap crossfade
    wn = int(round(xf_wrap * sr))
    period_n = len(raw) - wn
    t = np.linspace(0.0, math.pi * 0.5, wn, dtype=np.float32)[:, None]
    body = raw[:period_n].copy()
    body[:wn] = raw[period_n:] * np.cos(t) + raw[:wn] * np.sin(t)

    # Mirror pad around loopStart / loopEnd to shield against AAC frame encoder delay
    pn = int(round(pad_s * sr))
    if pn > 0 and pn < period_n:
        padded = np.concatenate([body[-pn:], body, body[:pn]], axis=0)
        return padded, pad_s, pad_s + period_n / sr
    return body, 0.0, period_n / sr


def loop_seam_delta_db(sig: np.ndarray, loop_start_s: float, loop_end_s: float, sr: int = DEFAULT_SR) -> float:
    """Measure absolute RMS jump (dB) across the seamless loop wrap boundary."""
    mono = to_mono(sig)
    w = max(64, int(sr * 0.05))
    i_s = int(round(loop_start_s * sr))
    i_e = int(round(loop_end_s * sr))
    a = mono[i_s:min(len(mono), i_s + w)]
    b = mono[max(0, i_e - w):i_e]
    ra = float(np.sqrt(np.mean(np.square(a, dtype=np.float64)))) if len(a) else 1e-6
    rb = float(np.sqrt(np.mean(np.square(b, dtype=np.float64)))) if len(b) else 1e-6
    return float(abs(20.0 * math.log10(max(ra, 1e-6) / max(rb, 1e-6))))


def brown_noise(seed: int, n_samples: int) -> np.ndarray:
    """Deterministic unit-RMS brown noise (useful for subtle 60-260 Hz ground glue)."""
    rng = np.random.default_rng(seed)
    w = rng.standard_normal(n_samples).astype(np.float64)
    y = np.cumsum(w)
    y -= np.mean(y)
    # Remove DC drift gently
    y_f = hp(y.astype(np.float32), 25.0)
    rms = float(np.sqrt(np.mean(np.square(y_f, dtype=np.float64))))
    return (y_f / max(rms, 1e-6)).astype(np.float32)
