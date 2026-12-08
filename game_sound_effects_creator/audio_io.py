"""Cross-platform audio/video decoding and AAC/WAV encoding.

Prefers macOS native `/usr/bin/afconvert` (decodes MP4 native audio directly with zero
`ffmpeg` dependency) and falls back cleanly to `ffmpeg` on Linux/Windows. Includes a
strict RIFF WAV reader that handles `WAVE_FORMAT_EXTENSIBLE` (format tag `65534` /
`0xFFFE`), which breaks Python's stdlib `wave.open()` on stereo `afconvert` output.
"""
from __future__ import annotations

import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import DEFAULT_SR

_AFCONVERT = Path("/usr/bin/afconvert")


def read_wav_float32(path: Path) -> tuple[np.ndarray, int]:
    """Read uncompressed PCM (8/16/24/32-bit) or IEEE float32 WAV, including tag 65534."""
    raw = path.read_bytes()
    if len(raw) < 44 or raw[0:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError(f"Not a RIFF/WAVE file: {path}")

    pos = 12
    fmt_tag = None
    channels = 0
    sr = 0
    bits = 0
    data_bytes = b""

    while pos + 8 <= len(raw):
        cid = raw[pos:pos + 4]
        csz = struct.unpack_from("<I", raw, pos + 4)[0]
        cstart = pos + 8
        cend = min(len(raw), cstart + csz)
        if cid == b"fmt ":
            if csz < 16:
                raise ValueError(f"Truncated fmt chunk in {path}")
            fmt_tag, channels, sr, _br, _ba, bits = struct.unpack_from("<HHIIHH", raw, cstart)
            if fmt_tag == 0xFFFE and csz >= 40:  # WAVE_FORMAT_EXTENSIBLE (65534)
                subfmt = struct.unpack_from("<H", raw, cstart + 24)[0]
                fmt_tag = subfmt
        elif cid == b"data":
            data_bytes = raw[cstart:cend]
        pos = cstart + csz + (csz & 1)

    if fmt_tag is None or channels <= 0 or sr <= 0 or not data_bytes:
        raise ValueError(f"Missing fmt/data chunk in {path}")

    if fmt_tag == 3 and bits == 32:
        arr = np.frombuffer(data_bytes, dtype="<f4").astype(np.float32)
    elif fmt_tag == 1 and bits == 16:
        arr = np.frombuffer(data_bytes, dtype="<i2").astype(np.float32) / 32768.0
    elif fmt_tag == 1 and bits == 32:
        arr = np.frombuffer(data_bytes, dtype="<i4").astype(np.float32) / 2147483648.0
    elif fmt_tag == 1 and bits == 24:
        b = np.frombuffer(data_bytes, dtype=np.uint8)
        n_samp = len(b) // 3
        b = b[:n_samp * 3].reshape(n_samp, 3)
        signed = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        signed = np.where(signed >= 0x800000, signed - 0x1000000, signed)
        arr = signed.astype(np.float32) / 8388608.0
    elif fmt_tag == 1 and bits == 8:
        arr = (np.frombuffer(data_bytes, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"Unsupported WAV encoding fmt={fmt_tag} bits={bits} in {path}")

    if channels > 1:
        frames = len(arr) // channels
        arr = arr[:frames * channels].reshape(frames, channels)
    return arr.copy(), int(sr)


def write_wav_pcm16(sig: np.ndarray, path: Path, sr: int = DEFAULT_SR) -> None:
    """Write mono (N,) or stereo (N, 2) float32 array in [-1, 1] as standard PCM-16 WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    x = np.clip(np.asarray(sig, dtype=np.float32), -1.0, 1.0)
    if x.ndim == 1:
        channels = 1
        pcm = np.round(x * 32767.0).astype("<i2").tobytes()
    elif x.ndim == 2:
        channels = int(x.shape[1])
        pcm = np.round(x * 32767.0).astype("<i2").tobytes()
    else:
        raise ValueError(f"Expected 1-D or 2-D audio array, got shape {x.shape}")

    byte_rate = sr * channels * 2
    block_align = channels * 2
    data_sz = len(pcm)
    riff_sz = 36 + data_sz
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", riff_sz, b"WAVE",
        b"fmt ", 16, 1, channels, sr, byte_rate, block_align, 16,
        b"data", data_sz,
    )
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(header + pcm)
    tmp.replace(path)


def _find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def decode_audio(path: Path, sr: int = DEFAULT_SR) -> np.ndarray:
    """Decode any audio or video file (`.mp4/.m4a/.mp3/.wav/.flac/.ogg`) to float32 @ `sr`."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Missing media file: {path}")

    if path.suffix.lower() == ".wav":
        arr, file_sr = read_wav_float32(path)
        if file_sr == sr:
            return arr

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tw = Path(tf.name)
    try:
        if _AFCONVERT.is_file():
            r = subprocess.run(
                [str(_AFCONVERT), "-f", "WAVE", "-d", f"LEI16@{sr}", str(path), str(tw)],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                ff = _find_ffmpeg()
                if not ff:
                    raise RuntimeError(f"afconvert decode failed for {path.name}: {r.stderr.strip()}")
                subprocess.run(
                    [ff, "-y", "-i", str(path), "-vn", "-ar", str(sr), "-c:a", "pcm_s16le", str(tw)],
                    check=True, capture_output=True,
                )
        else:
            ff = _find_ffmpeg()
            if not ff:
                raise RuntimeError("Neither macOS /usr/bin/afconvert nor ffmpeg is available.")
            subprocess.run(
                [ff, "-y", "-i", str(path), "-vn", "-ar", str(sr), "-c:a", "pcm_s16le", str(tw)],
                check=True, capture_output=True,
            )
        arr, _ = read_wav_float32(tw)
        return arr
    finally:
        tw.unlink(missing_ok=True)


def encode_m4a(
    sig: np.ndarray,
    out_path: Path,
    *,
    sr: int = DEFAULT_SR,
    mono: bool = False,
    bitrate: int = 96000,
    fade_in_ms: float = 1.0,
    fade_out_ms: float = 12.0,
) -> dict:
    """Encode float32 audio array to AAC-LC `.m4a` (atomic write) and return stats."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    x = np.asarray(sig, dtype=np.float32).copy()
    if mono and x.ndim == 2:
        x = x.mean(axis=1).astype(np.float32)
    elif not mono and x.ndim == 1:
        x = np.stack([x, x], axis=1)

    n = len(x)
    fi = min(int(sr * fade_in_ms / 1000.0), n // 4)
    fo = min(int(sr * fade_out_ms / 1000.0), n // 2)
    if fi > 0:
        ramp = np.linspace(0.0, 1.0, fi, dtype=np.float32)
        x[:fi] *= ramp if x.ndim == 1 else ramp[:, None]
    if fo > 0:
        ramp = np.linspace(1.0, 0.0, fo, dtype=np.float32)
        x[-fo:] *= ramp if x.ndim == 1 else ramp[:, None]

    x = np.clip(x, -0.99, 0.99)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tw = Path(tf.name)
    tmp_out = out_path.with_suffix(".m4a.tmp")
    try:
        write_wav_pcm16(x, tw, sr=sr)
        if _AFCONVERT.is_file():
            subprocess.run(
                [
                    str(_AFCONVERT), "-f", "m4af", "-d", "aac",
                    "-b", str(int(bitrate)), "-s", "2",
                    str(tw), str(tmp_out),
                ],
                check=True, capture_output=True,
            )
        else:
            ff = _find_ffmpeg()
            if not ff:
                raise RuntimeError("Neither /usr/bin/afconvert nor ffmpeg found for AAC encoding.")
            ch = "1" if mono else "2"
            subprocess.run(
                [
                    ff, "-y", "-i", str(tw), "-c:a", "aac", "-b:a", str(int(bitrate)),
                    "-ac", ch, "-movflags", "+faststart", str(tmp_out),
                ],
                check=True, capture_output=True,
            )
        tmp_out.replace(out_path)
        dec = decode_audio(out_path, sr=sr)
        return {
            "duration": float(len(dec) / sr),
            "size_bytes": int(out_path.stat().st_size),
            "channels": 1 if dec.ndim == 1 else int(dec.shape[1]),
        }
    finally:
        tw.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)


def check_mp4_header(path: Path, min_bytes: int = 128) -> bool:
    """Verify `.m4a` / `.mp4` exists, exceeds `min_bytes`, and contains an ISO `ftyp` atom."""
    if not path.is_file() or path.stat().st_size < min_bytes:
        return False
    return b"ftyp" in path.read_bytes()[:20]


def valid_media_with_audio(path: Path, *, min_bytes: int = 80_000, min_rms: float = 1e-4, min_dur_s: float = 1.0) -> bool:
    """Verify a downloaded raw clip (e.g. MP4) contains real, non-silent decodable audio."""
    if not path.is_file() or path.stat().st_size < min_bytes:
        return False
    try:
        sig = decode_audio(path)
    except Exception:
        return False
    if len(sig) / DEFAULT_SR < min_dur_s:
        return False
    rms = float(np.sqrt(np.mean(np.square(sig, dtype=np.float64))))
    return rms >= min_rms
