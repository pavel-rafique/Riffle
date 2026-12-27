"""High-end Audio Quality Analysis engine for Riffle.

Zero extra Python dependencies: uses ``ffmpeg`` (plus optional ``flac`` for
native MD5 stream verification) and pure-Python DSP (Radix-2 FFT, effective
bit-depth LSB inspection, TT-DR Dynamic Range, and phase/dual-mono analysis).

Supports every audio format Riffle handles:
- Lossless PCM: FLAC, WAV, AIFF, ALAC (.m4a), WavPack (.wv), APE
- DSD: DSF, DFF (handled with DSD-aware ultrasonic noise-floor rules)
- Lossy: MP3, Opus, Ogg Vorbis, AAC (.m4a/.m4b/.aac), Musepack, WMA
"""

from __future__ import annotations

import array
import cmath
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.scanner import DSD_EXTENSIONS, Track

# ---------------------------------------------------------------------------
# Engine Detection & Constants
# ---------------------------------------------------------------------------

SUBPROCESS_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

FFT_SIZE = 2048
_FFT_HALF = FFT_SIZE // 2
_HANN_WINDOW = tuple(
    0.5 * (1.0 - math.cos(2.0 * math.pi * i / (FFT_SIZE - 1))) for i in range(FFT_SIZE)
)
_HANN_NORM = sum(_HANN_WINDOW) or 1.0


def _build_bit_reverse(n: int) -> tuple[int, ...]:
    bits = n.bit_length() - 1
    out = [0] * n
    for i in range(n):
        rev = 0
        x = i
        for _ in range(bits):
            rev = (rev << 1) | (x & 1)
            x >>= 1
        out[i] = rev
    return tuple(out)


def _build_twiddles(n: int) -> list[list[complex]]:
    stages: list[list[complex]] = []
    size = 2
    while size <= n:
        half = size // 2
        angle_step = -2.0 * math.pi / size
        stages.append([cmath.exp(1j * angle_step * k) for k in range(half)])
        size <<= 1
    return stages


_BIT_REV = _build_bit_reverse(FFT_SIZE)
_TWIDDLES = _build_twiddles(FFT_SIZE)

COLORMAPS = [
    ("Magma", "magma"),
    ("Intensity (Spek)", "intensity"),
    ("Plasma", "plasma"),
    ("Fiery (Inferno)", "fiery"),
    ("Viridis", "viridis"),
    ("Cool", "cool"),
]


def _find_quality_binary(name: str) -> Optional[str]:
    """Find ffmpeg/ffprobe/flac in bundled bin/ (portable/PyInstaller) or system PATH."""
    exe_name = f"{name}.exe" if sys.platform == "win32" else name
    search_roots: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            search_roots.append(Path(meipass))
        search_roots.append(Path(sys.executable).resolve().parent)
    else:
        search_roots.append(Path(__file__).resolve().parent.parent)

    for root in search_roots:
        for candidate in (root / "bin" / exe_name, root / exe_name):
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


def detect_quality_engines() -> dict[str, bool]:
    """Return availability of external CLI tools used by the quality engine."""
    return {
        "ffmpeg": bool(_find_quality_binary("ffmpeg")),
        "ffprobe": bool(_find_quality_binary("ffprobe")),
        "flac": bool(_find_quality_binary("flac")),
    }


# ---------------------------------------------------------------------------
# Result Model
# ---------------------------------------------------------------------------

VERDICT_SEVERITY: dict[str, int] = {
    "Corrupt": 5,
    "Error": 5,
    "Likely Transcode": 4,
    "Fake Hi-Res": 3,
    "Fake 24-bit": 3,
    "Suspect": 2,
    "Clipped / Low DR": 2,
    "Natural Roll-off": 1,
    "Lossy (OK)": 0,
    "DSD (OK)": 0,
    "Genuine Lossless": 0,
    "Genuine Hi-Res": 0,
}


@dataclass
class AudioQualityResult:
    abs_path: str
    title: str
    artist: str
    album: str
    fmt: str
    is_lossless: bool
    is_hires: bool
    is_dsd: bool
    sample_rate: int
    bit_depth: int
    bitrate: int
    duration: int
    size: int

    # Verdict & summary
    verdict: str = "Genuine Lossless"
    severity: int = 0
    quality_score: int = 100
    summary: str = ""
    details: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    # Spectral metrics
    nyquist_hz: float = 0.0
    cutoff_hz: float = 0.0
    shelf_drop_db: float = 0.0
    ultrasonic_db: float = -120.0
    psd_freqs_hz: tuple[float, ...] = ()
    psd_avg_db: tuple[float, ...] = ()
    psd_peak_db: tuple[float, ...] = ()

    # Bit-depth metrics
    effective_bit_depth: int = 0
    bit_depth_note: str = ""

    # Mastering & signal metrics
    dr_score: Optional[float] = None
    crest_factor_db: Optional[float] = None
    rms_level_dbfs: Optional[float] = None
    lufs_integrated: Optional[float] = None
    lra_lu: Optional[float] = None
    true_peak_dbtp: Optional[float] = None
    sample_peak_dbfs: Optional[float] = None
    clipped_samples: int = 0
    dc_offset: Optional[float] = None
    lr_balance_db: Optional[float] = None
    phase_correlation: Optional[float] = None
    is_dual_mono: bool = False
    channels: int = 2
    ch1_peak_db: Optional[float] = None
    ch1_rms_db: Optional[float] = None
    ch1_dr: Optional[float] = None
    ch2_peak_db: Optional[float] = None
    ch2_rms_db: Optional[float] = None
    ch2_dr: Optional[float] = None

    # Integrity & forensic metrics
    integrity_status: str = "Skipped (Fast)"
    integrity_errors: str = ""
    flac_md5: str = ""
    total_samples: int = 0
    ch1_clipped: int = 0
    ch2_clipped: int = 0
    lossy_pattern_codec: str = ""  # "", "MP3 (576-sample)", "AAC (1024-sample)", "Opus (960-sample)"
    lossy_pattern_strength: float = 0.0
    leading_silence_sec: float = 0.0
    trailing_silence_sec: float = 0.0
    abrupt_ending: bool = False
    scan_mode: str = "full"

    @property
    def is_problem(self) -> bool:
        return self.severity >= 2

    @property
    def cutoff_khz(self) -> float:
        return self.cutoff_hz / 1000.0 if self.cutoff_hz > 0 else 0.0


# ---------------------------------------------------------------------------
# Pure-Python Radix-2 FFT & Spectral Cutoff Analyzer
# ---------------------------------------------------------------------------


def _fft_power_db(samples: list[float]) -> list[float]:
    """Compute single-sided power spectrum (dBFS) for a 2048-sample real frame."""
    # Apply Hann window & bit-reverse permutation in one pass
    buf = [0j] * FFT_SIZE
    for i in range(FFT_SIZE):
        buf[_BIT_REV[i]] = complex(samples[i] * _HANN_WINDOW[i], 0.0)

    size = 2
    for twiddles in _TWIDDLES:
        half = size >> 1
        for start in range(0, FFT_SIZE, size):
            for k in range(half):
                t = twiddles[k] * buf[start + k + half]
                u = buf[start + k]
                buf[start + k] = u + t
                buf[start + k + half] = u - t
        size <<= 1

    scale = 2.0 / _HANN_NORM
    out = [-120.0] * (_FFT_HALF + 1)
    for i in range(_FFT_HALF + 1):
        mag = abs(buf[i]) * scale
        if mag > 1e-6:
            out[i] = max(-120.0, 20.0 * math.log10(mag))
    return out


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return -120.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))
    return s[idx]


def _extract_pcm_window(
    file_path: str,
    start_sec: float,
    dur_sec: float,
    sample_rate: int,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> list[float]:
    """Decode a mono float32 PCM window at native (or capped) sample rate."""
    if cancel_check is not None and cancel_check():
        return []
    ffmpeg_bin = _find_quality_binary("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{max(0.0, start_sec):.2f}",
        "-t",
        f"{dur_sec:.2f}",
        "-i",
        file_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "-",
    ]
    try:
        _rc, raw, _err, was_cancelled = _run_cancellable_bytes(
            cmd, timeout_sec=20.0, cancel_check=cancel_check
        )
        if was_cancelled:
            return []
    except Exception:
        return []
    n = len(raw) // 4
    if n < FFT_SIZE:
        return []
    arr = array.array("f")
    arr.frombytes(raw[: n * 4])
    if sys.byteorder != "little":
        arr.byteswap()
    return arr.tolist()


def analyze_spectrum(
    file_path: str,
    sample_rate: int,
    duration: int,
    is_dsd: bool = False,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, object]:
    """Compute Average & 95th-percentile Peak PSD and detect frequency cutoff / shelf."""
    # Cap analysis rate at 192 kHz (Nyquist 96 kHz) for DSD/DXD speed
    if is_dsd:
        eff_sr = 88200  # Shows up to 44.1 kHz cleanly, including DSD noise shaping
    elif sample_rate > 192000:
        eff_sr = 192000
    elif sample_rate >= 8000:
        eff_sr = sample_rate
    else:
        eff_sr = 44100

    nyquist = eff_sr / 2.0
    dur = max(1, duration or 30)

    # Pick up to 5 representative slices across the track
    if dur <= 6:
        offsets = [0.0]
        win_sec = min(4.0, float(dur))
    elif dur <= 20:
        offsets = [dur * 0.2, dur * 0.5, dur * 0.75]
        win_sec = 1.6
    else:
        offsets = [dur * 0.15, dur * 0.33, dur * 0.50, dur * 0.68, dur * 0.84]
        win_sec = 1.4

    spectra: list[list[float]] = []
    for off in offsets:
        if cancel_check is not None and cancel_check():
            break
        pcm = _extract_pcm_window(file_path, off, win_sec, eff_sr, cancel_check=cancel_check)
        if len(pcm) < FFT_SIZE:
            continue
        # Sample up to 5 evenly-spaced frames from each slice
        max_start = len(pcm) - FFT_SIZE
        n_frames = 5 if max_start >= FFT_SIZE else 1
        step = max(1, max_start // max(1, n_frames - 1)) if n_frames > 1 else 1
        for fi in range(n_frames):
            pos = min(max_start, fi * step)
            frame = pcm[pos : pos + FFT_SIZE]
            # Skip near-silent or non-finite frames (RMS < -55 dBFS)
            rms_sq = sum(x * x for x in frame) / FFT_SIZE
            if not math.isfinite(rms_sq) or rms_sq < 3.16e-6:  # ~ -55 dBFS
                continue
            spectra.append(_fft_power_db(frame))

    # Fallback if track is very quiet: take first window regardless of RMS
    if not spectra and not (cancel_check is not None and cancel_check()):
        pcm = _extract_pcm_window(
            file_path, 0.0, min(3.0, float(dur)), eff_sr, cancel_check=cancel_check
        )
        if len(pcm) >= FFT_SIZE:
            first_frame = pcm[:FFT_SIZE]
            if all(math.isfinite(x) for x in first_frame):
                spectra.append(_fft_power_db(first_frame))

    if not spectra:
        return {
            "nyquist_hz": nyquist,
            "cutoff_hz": 0.0,
            "shelf_drop_db": 0.0,
            "ultrasonic_db": -120.0,
            "psd_freqs_hz": (),
            "psd_avg_db": (),
            "psd_peak_db": (),
        }

    n_bins = _FFT_HALF + 1
    bin_hz = eff_sr / FFT_SIZE
    avg_db = [0.0] * n_bins
    peak_db = [0.0] * n_bins
    n_spec = len(spectra)
    for b in range(n_bins):
        col = [s[b] for s in spectra]
        avg_db[b] = sum(col) / n_spec
        peak_db[b] = _percentile(col, 0.95)

    # Smooth peak curve lightly (5-bin moving average) for robust cutoff estimation
    smooth_peak = list(peak_db)
    for b in range(2, n_bins - 2):
        smooth_peak[b] = (
            peak_db[b - 2] + peak_db[b - 1] + peak_db[b] + peak_db[b + 1] + peak_db[b + 2]
        ) / 5.0

    # Midrange reference level (1 kHz – 6 kHz)
    b_1k = max(1, int(1000.0 / bin_hz))
    b_6k = min(n_bins - 1, max(b_1k + 1, int(6000.0 / bin_hz)))
    mid_ref = sum(smooth_peak[b_1k:b_6k]) / max(1, b_6k - b_1k)

    # Estimate noise floor from top 3% of bins (if signal rolls off)
    floor_thresh = max(-92.0, mid_ref - 44.0)

    # Scan downwards from near-Nyquist to find highest frequency bin with meaningful energy
    top_bin = min(n_bins - 2, int((nyquist * 0.985) / bin_hz))
    cutoff_bin = top_bin
    # Require 4 consecutive bins above threshold to ignore isolated spurs
    found_cutoff = False
    for b in range(top_bin, b_1k, -1):
        if (
            smooth_peak[b] > floor_thresh
            and smooth_peak[b - 1] > floor_thresh
            and smooth_peak[b - 2] > floor_thresh
        ):
            cutoff_bin = b
            found_cutoff = True
            break
    if not found_cutoff:
        cutoff_bin = b_1k

    cutoff_hz = min(nyquist, cutoff_bin * bin_hz)

    # Measure Brickwall Shelf Steepness around cutoff_hz:
    # Compare mean peak energy in [cutoff - 1.2 kHz, cutoff - 0.2 kHz]
    # vs [cutoff + 0.3 kHz, cutoff + 1.5 kHz]
    shelf_drop_db = 0.0
    if cutoff_hz < nyquist - 1000.0:
        b_lo1 = max(b_1k, int((cutoff_hz - 1300.0) / bin_hz))
        b_lo2 = max(b_lo1 + 1, int((cutoff_hz - 200.0) / bin_hz))
        b_hi1 = min(n_bins - 2, int((cutoff_hz + 350.0) / bin_hz))
        b_hi2 = min(n_bins - 1, max(b_hi1 + 1, int((cutoff_hz + 1800.0) / bin_hz)))
        if b_lo2 > b_lo1 and b_hi2 > b_hi1:
            below_lvl = sum(smooth_peak[b_lo1:b_lo2]) / (b_lo2 - b_lo1)
            above_lvl = sum(smooth_peak[b_hi1:b_hi2]) / (b_hi2 - b_hi1)
            shelf_drop_db = max(0.0, below_lvl - above_lvl)

    # Also check for a sharp internal shelf (e.g. MP3 16kHz / 19.5kHz / 22kHz wall
    # even if there's faint dither noise above it)
    max_local_drop = shelf_drop_db
    best_shelf_hz = cutoff_hz
    scan_lo = max(b_1k, int(13000.0 / bin_hz))
    scan_hi = min(n_bins - 4, int(min(nyquist - 1200.0, 25500.0) / bin_hz))
    w_bins = max(3, int(900.0 / bin_hz))
    gap_bins = max(2, int(450.0 / bin_hz))
    for b in range(scan_lo, scan_hi):
        lo_start = max(b_1k, b - w_bins)
        hi_end = min(n_bins - 1, b + gap_bins + w_bins)
        hi_start = min(hi_end - 1, b + gap_bins)
        if b > lo_start and hi_end > hi_start:
            below_e = sum(smooth_peak[lo_start:b]) / (b - lo_start)
            above_e = sum(smooth_peak[hi_start:hi_end]) / (hi_end - hi_start)
            drop = below_e - above_e
            # Only treat as a real brickwall if below has real music and above is near floor
            if drop > max_local_drop and below_e > mid_ref - 32.0 and above_e < mid_ref - 36.0:
                max_local_drop = drop
                best_shelf_hz = b * bin_hz

    if max_local_drop >= 18.0 and best_shelf_hz < cutoff_hz:
        cutoff_hz = best_shelf_hz
        shelf_drop_db = max_local_drop

    # Ultrasonic energy check (for Hi-Res > 48 kHz)
    ultrasonic_db = -120.0
    if nyquist > 26000.0:
        b_u1 = int(23500.0 / bin_hz)
        b_u2 = min(n_bins - 1, int(min(nyquist * 0.92, 44000.0) / bin_hz))
        if b_u2 > b_u1:
            ultrasonic_db = sum(smooth_peak[b_u1:b_u2]) / (b_u2 - b_u1)

    # Downsample PSD to ~180 points for fast UI plotting
    target_pts = 180
    step_f = max(1, n_bins // target_pts)
    ds_freqs: list[float] = []
    ds_avg: list[float] = []
    ds_peak: list[float] = []
    for b in range(0, n_bins, step_f):
        end_b = min(n_bins, b + step_f)
        ds_freqs.append(round(((b + end_b - 1) * 0.5) * bin_hz, 1))
        ds_avg.append(round(sum(avg_db[b:end_b]) / (end_b - b), 2))
        ds_peak.append(round(max(peak_db[b:end_b]), 2))

    return {
        "nyquist_hz": nyquist,
        "cutoff_hz": round(cutoff_hz, 1),
        "shelf_drop_db": round(shelf_drop_db, 1),
        "ultrasonic_db": round(ultrasonic_db, 1),
        "psd_freqs_hz": tuple(ds_freqs),
        "psd_avg_db": tuple(ds_avg),
        "psd_peak_db": tuple(ds_peak),
    }


# ---------------------------------------------------------------------------
# True / Effective Bit-Depth Analyzer (Fake 24-bit Detector)
# ---------------------------------------------------------------------------


def analyze_effective_bit_depth(
    file_path: str,
    reported_bit_depth: int,
    duration: int,
    is_lossless: bool,
    is_dsd: bool,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> tuple[int, str]:
    """Detect zero-padded LSBs in 24/32-bit lossless files (e.g. Fake 24-bit)."""
    if is_dsd:
        return 1, "1-bit DSD"
    if not is_lossless:
        return 0, "Lossy (Float)"
    if reported_bit_depth <= 16:
        return reported_bit_depth or 16, f"{reported_bit_depth or 16}-bit"

    # Sample up to 6 seconds from the middle of the track as raw s32le
    start_sec = max(0.0, (duration * 0.35) if duration > 10 else 0.0)
    ffmpeg_bin = _find_quality_binary("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{start_sec:.2f}",
        "-t",
        "5.0",
        "-i",
        file_path,
        "-vn",
        "-f",
        "s32le",
        "-",
    ]
    try:
        _rc, raw, _err, was_cancelled = _run_cancellable_bytes(
            cmd, timeout_sec=20.0, cancel_check=cancel_check
        )
        if was_cancelled:
            return reported_bit_depth, f"{reported_bit_depth}-bit"
    except Exception:
        return reported_bit_depth, f"{reported_bit_depth}-bit"

    n = len(raw) // 4
    if n < 256:
        return reported_bit_depth, f"{reported_bit_depth}-bit"

    arr = array.array("I")
    arr.frombytes(raw[: n * 4])
    if sys.byteorder != "little":
        arr.byteswap()

    # Bitwise OR all unsigned 32-bit sample words; ffmpeg places 24-bit PCM in top 24 bits
    # (bottom 8 bits are always 0 for 24-bit in s32le, bottom 16 bits are 0 for 16-bit in s32le).
    or_mask = 0
    non_zero = 0
    # Stride slightly if huge (>250k samples) to stay instant
    stride = max(1, n // 250000)
    for i in range(0, n, stride):
        v = arr[i]
        if v:
            or_mask |= v
            non_zero += 1

    if non_zero < 32 or or_mask == 0:
        return reported_bit_depth, f"{reported_bit_depth}-bit (Silent slice)"

    # Count trailing zero bits in the 32-bit representation
    tz = (or_mask & -or_mask).bit_length() - 1
    eff_bits = max(8, 32 - tz)
    eff_bits = min(eff_bits, reported_bit_depth)

    if reported_bit_depth >= 24 and eff_bits <= 16:
        return 16, f"16-bit padded in {reported_bit_depth}-bit"
    if reported_bit_depth >= 24 and eff_bits <= 20:
        return eff_bits, f"{eff_bits}-bit active in {reported_bit_depth}-bit"
    return eff_bits, f"{eff_bits}-bit (Genuine)"


# ---------------------------------------------------------------------------
# Single-Pass Mastering (DR, LUFS, True Peak, Clipping, Phase) + Integrity
# ---------------------------------------------------------------------------

_RE_LUFS = re.compile(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS")
_RE_LRA = re.compile(r"\bLRA:\s*(-?\d+(?:\.\d+)?)\s*LU")
_RE_TRUE_PEAK = re.compile(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS")
_RE_DC_OFFSET = re.compile(r"DC offset:\s*(-?\d+(?:\.\d+)?)")
_RE_PEAK_LEVEL = re.compile(r"Peak level dB:\s*(-?\d+(?:\.\d+)?|-inf)")
_RE_RMS_LEVEL = re.compile(r"RMS level dB:\s*(-?\d+(?:\.\d+)?|-inf)")
_RE_CREST = re.compile(r"Crest factor:\s*(\d+(?:\.\d+)?)")
_RE_FLAT_FACTOR = re.compile(r"Flat factor:\s*(\d+(?:\.\d+)?)")
_RE_FLAT_COUNT = re.compile(r"Peak count:\s*(\d+)")


def _compute_dr_and_phase_from_pcm(raw_pcm: bytes, sr: int = 11025) -> dict[str, object]:
    """Compute TT-DR Dynamic Range (3-second blocks) and L/R Phase Correlation."""
    n_frames = len(raw_pcm) // 4  # 2 channels * int16
    if n_frames < sr:
        return {
            "dr_score": None,
            "phase_correlation": None,
            "lr_balance_db": None,
            "is_dual_mono": False,
        }

    arr = array.array("h")
    arr.frombytes(raw_pcm[: n_frames * 4])
    if sys.byteorder != "little":
        arr.byteswap()

    block_frames = sr * 3  # 3-second TT-DR blocks
    l_rms_list: list[float] = []
    r_rms_list: list[float] = []
    l_peak_list: list[float] = []
    r_peak_list: list[float] = []

    sum_l2 = 0.0
    sum_r2 = 0.0
    sum_lr = 0.0
    inv = 1.0 / 32768.0

    for start in range(0, n_frames, block_frames):
        end = min(n_frames, start + block_frames)
        count = end - start
        if count < sr:  # ignore trailing <1s tail
            continue
        bl_sq = 0.0
        br_sq = 0.0
        bl_pk = 0.0
        br_pk = 0.0
        # Subsample every 2nd frame for phase/RMS speed (still 5.5 kHz, plenty for RMS/DR)
        for i in range(start * 2, end * 2, 4):
            lv = arr[i] * inv
            rv = arr[i + 1] * inv
            bl_sq += lv * lv
            br_sq += rv * rv
            al = abs(lv)
            ar = abs(rv)
            if al > bl_pk:
                bl_pk = al
            if ar > br_pk:
                br_pk = ar
            sum_l2 += lv * lv
            sum_r2 += rv * rv
            sum_lr += lv * rv

        n_used = max(1, (end - start) // 2)
        # AES-17 / TT-DR RMS includes sqrt(2) factor (+3.01 dB)
        l_rms_list.append(math.sqrt(2.0 * bl_sq / n_used))
        r_rms_list.append(math.sqrt(2.0 * br_sq / n_used))
        l_peak_list.append(bl_pk)
        r_peak_list.append(br_pk)

    def _channel_dr(rms_vals: list[float], pk_vals: list[float]) -> Optional[float]:
        if not rms_vals or not pk_vals:
            return None
        rms_sorted = sorted(rms_vals, reverse=True)
        top_n = max(1, int(round(len(rms_sorted) * 0.20)))
        top_rms = math.sqrt(sum(v * v for v in rms_sorted[:top_n]) / top_n)
        pk_sorted = sorted(pk_vals, reverse=True)
        pk_ref = pk_sorted[1] if len(pk_sorted) >= 2 else pk_sorted[0]
        if top_rms <= 1e-7 or pk_ref <= 1e-7:
            return None
        return max(0.0, 20.0 * math.log10(pk_ref / top_rms))

    dr_l = _channel_dr(l_rms_list, l_peak_list)
    dr_r = _channel_dr(r_rms_list, r_peak_list)
    if dr_l is not None and dr_r is not None:
        dr_score = round((dr_l + dr_r) * 0.5, 1)
    else:
        dr_score = round(dr_l, 1) if dr_l is not None else (round(dr_r, 1) if dr_r is not None else None)

    phase_corr: Optional[float] = None
    lr_balance_db: Optional[float] = None
    is_dual_mono = False
    denom = math.sqrt(sum_l2 * sum_r2)
    if denom > 1e-9:
        phase_corr = round(max(-1.0, min(1.0, sum_lr / denom)), 4)
        rms_l_tot = math.sqrt(sum_l2)
        rms_r_tot = math.sqrt(sum_r2)
        if rms_l_tot > 1e-9 and rms_r_tot > 1e-9:
            lr_balance_db = round(20.0 * math.log10(rms_l_tot / rms_r_tot), 2)
        if phase_corr >= 0.9995 and (lr_balance_db is not None and abs(lr_balance_db) < 0.08):
            is_dual_mono = True

    # Leading/trailing digital silence & abrupt mid-note truncation check (0.1s chunks)
    chunk_f = max(1, sr // 10)  # 0.1s
    n_chunks = n_frames // chunk_f
    leading_sil = 0.0
    trailing_sil = 0.0
    abrupt_ending = False
    if n_chunks >= 5:
        chunk_db: list[float] = []
        for ci in range(n_chunks):
            c_st = ci * chunk_f * 2
            c_en = min(len(arr), (ci + 1) * chunk_f * 2)
            sq = 0.0
            cnt = 0
            for j in range(c_st, c_en, 4):
                lv = arr[j] * inv
                rv = arr[j + 1] * inv
                sq += 0.5 * (lv * lv + rv * rv)
                cnt += 1
            rms_c = math.sqrt(sq / max(1, cnt))
            db_c = 20.0 * math.log10(rms_c) if rms_c > 1e-6 else -120.0
            chunk_db.append(db_c)

        # Leading silence (< -58 dBFS)
        lead_n = 0
        for db_c in chunk_db:
            if db_c < -58.0:
                lead_n += 1
            else:
                break
        leading_sil = round(lead_n * 0.1, 1)

        # Trailing silence (< -58 dBFS)
        trail_n = 0
        for db_c in reversed(chunk_db):
            if db_c < -58.0:
                trail_n += 1
            else:
                break
        trailing_sil = round(trail_n * 0.1, 1)

        # Abrupt truncation: track is >= 10s, zero trailing silence, and final 0.1s is loud (> -14 dBFS)
        if n_chunks >= 100 and trail_n == 0 and chunk_db[-1] > -14.0:
            abrupt_ending = True

    return {
        "dr_score": dr_score,
        "ch1_dr": round(dr_l, 1) if dr_l is not None else None,
        "ch2_dr": round(dr_r, 1) if dr_r is not None else None,
        "phase_correlation": phase_corr,
        "lr_balance_db": lr_balance_db,
        "is_dual_mono": is_dual_mono,
        "leading_silence_sec": leading_sil,
        "trailing_silence_sec": trailing_sil,
        "abrupt_ending": abrupt_ending,
    }


def _run_cancellable_bytes(
    cmd: list[str],
    timeout_sec: float,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> tuple[int, bytes, bytes, bool]:
    """Runs a subprocess with byte stdout/stderr, responsive to cancel_check and timeout_sec.

    Returns ``(returncode, stdout_bytes, stderr_bytes, was_cancelled)``.
    Raises ``subprocess.TimeoutExpired`` on timeout.
    """
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=SUBPROCESS_FLAGS,
    )
    deadline = time.monotonic() + float(timeout_sec)
    try:
        while True:
            if cancel_check is not None and cancel_check():
                try:
                    proc.terminate()
                    proc.communicate(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                        proc.communicate(timeout=2)
                    except Exception:
                        pass
                return -1, b"", b"", True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                try:
                    proc.kill()
                    proc.communicate(timeout=2)
                except Exception:
                    pass
                raise subprocess.TimeoutExpired(cmd, timeout_sec)
            try:
                out_b, err_b = proc.communicate(timeout=min(0.15, remaining))
                return proc.returncode, out_b or b"", err_b or b"", False
            except subprocess.TimeoutExpired:
                continue
    finally:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass


def _check_flac_native_integrity(
    file_path: str,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> tuple[str, str]:
    """Run ``flac -t --silent`` for bit-perfect frame + MD5 verification."""
    flac_bin = _find_quality_binary("flac")
    if not flac_bin:
        return "", ""
    try:
        rc, _out_b, err_b, cancelled = _run_cancellable_bytes(
            [flac_bin, "-t", "--silent", file_path],
            timeout_sec=120.0,
            cancel_check=cancel_check,
        )
    except Exception as exc:
        return "Corrupt", f"flac -t error: {exc}"
    if cancelled:
        return "", ""

    stderr = err_b.decode("utf-8", errors="replace").strip()
    if rc != 0:
        return "Corrupt", stderr or f"flac -t exited with code {rc}"
    if "md5 signature is unpopulated" in stderr.lower() or "md5" in stderr.lower() and "0000" in stderr:
        return "OK (No MD5)", "FLAC stream valid, but MD5 signature is unset"
    return "OK", ""


def analyze_mastering_and_integrity(
    file_path: str,
    fmt: str,
    timeout_sec: int = 180,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, object]:
    """Single-pass full-stream integrity + ebur128 + astats + TT-DR + phase."""
    out: dict[str, object] = {
        "dr_score": None,
        "crest_factor_db": None,
        "rms_level_dbfs": None,
        "lufs_integrated": None,
        "lra_lu": None,
        "true_peak_dbtp": None,
        "sample_peak_dbfs": None,
        "clipped_samples": 0,
        "dc_offset": None,
        "lr_balance_db": None,
        "phase_correlation": None,
        "is_dual_mono": False,
        "channels": 2,
        "total_samples": 0,
        "ch1_peak_db": None,
        "ch1_rms_db": None,
        "ch1_dr": None,
        "ch1_clipped": 0,
        "ch2_peak_db": None,
        "ch2_rms_db": None,
        "ch2_dr": None,
        "ch2_clipped": 0,
        "flac_md5": "",
        "leading_silence_sec": 0.0,
        "trailing_silence_sec": 0.0,
        "abrupt_ending": False,
        "integrity_status": "OK",
        "integrity_errors": "",
    }

    # Read embedded FLAC MD5 & exact sample count via mutagen (instant)
    try:
        import mutagen

        mf = mutagen.File(file_path)
        if mf is not None and mf.info is not None:
            ts = getattr(mf.info, "total_samples", 0) or 0
            if ts > 0:
                out["total_samples"] = int(ts)
            md5_sig = getattr(mf.info, "md5_signature", 0) or 0
            if md5_sig:
                out["flac_md5"] = f"{int(md5_sig):032x}"
    except Exception:
        pass

    # Optional native FLAC MD5 check
    if fmt.upper() == "FLAC" and _find_quality_binary("flac"):
        if cancel_check is not None and cancel_check():
            return out
        f_status, f_err = _check_flac_native_integrity(file_path, cancel_check=cancel_check)
        if f_status:
            out["integrity_status"] = f_status
            out["integrity_errors"] = f_err

    if cancel_check is not None and cancel_check():
        return out

    # Single-pass ffmpeg:
    # - Branch [a1]: ebur128=peak=true,astats=metadata=0:reset=0 -> null sink (prints to stderr)
    # - Branch [a2]: aresample=11025,aformat=channel_layouts=stereo -> s16le stdout (for TT-DR + phase)
    ffmpeg_bin = _find_quality_binary("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-hide_banner",
        "-v",
        "info",
        "-i",
        file_path,
        "-vn",
        "-filter_complex",
        "[0:a]asplit=2[a1][a2];[a1]ebur128=peak=true,astats=metadata=0:reset=0[out1];[a2]aresample=11025,aformat=sample_fmts=s16:channel_layouts=stereo[out2]",
        "-map",
        "[out1]",
        "-f",
        "null",
        "-",
        "-map",
        "[out2]",
        "-f",
        "s16le",
        "-",
    ]
    try:
        rc, stdout_bytes, stderr_bytes, cancelled = _run_cancellable_bytes(
            cmd, timeout_sec=float(timeout_sec), cancel_check=cancel_check
        )
    except subprocess.TimeoutExpired:
        out["integrity_status"] = "Corrupt"
        out["integrity_errors"] = "Decode timed out (possibly corrupt stream)"
        return out
    except Exception as exc:
        out["integrity_status"] = "Corrupt"
        out["integrity_errors"] = str(exc)
        return out

    if cancelled:
        return out

    stderr_text = stderr_bytes.decode("utf-8", errors="replace")

    # Check ffmpeg return code / fatal decode errors (only real decoder/demuxer diagnostics,
    # never filenames or embedded tag metadata printed under Input # / Metadata:)
    err_lines: list[str] = []
    for line in stderr_text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("["):
            continue
        low = stripped.lower()
        if any(
            kw in low
            for kw in (
                "corrupt",
                "invalid data",
                "error while decoding",
                "header missing",
                "truncated",
                "crc mismatch",
                "md5 mismatch",
                "failed to decode",
            )
        ):
            err_lines.append(stripped)

    if rc != 0 or err_lines:
        out["integrity_status"] = "Corrupt"
        combined = "; ".join(err_lines[:3]) if err_lines else f"ffmpeg exit code {rc}"
        if out["integrity_errors"]:
            out["integrity_errors"] = f"{out['integrity_errors']}; {combined}"
        else:
            out["integrity_errors"] = combined

    class _ProcShim:
        stdout = stdout_bytes
        returncode = rc

    proc = _ProcShim()

    # Parse EBU R128 Summary block (last match wins — that's the final Summary)
    m_lufs = list(_RE_LUFS.finditer(stderr_text))
    if m_lufs:
        out["lufs_integrated"] = round(float(m_lufs[-1].group(1)), 1)
    m_lra = list(_RE_LRA.finditer(stderr_text))
    if m_lra:
        out["lra_lu"] = round(float(m_lra[-1].group(1)), 1)
    m_tp = list(_RE_TRUE_PEAK.finditer(stderr_text))
    if m_tp:
        out["true_peak_dbtp"] = round(float(m_tp[-1].group(1)), 2)

    # Parse per-channel sections of astats (Channel: 1 / Channel: 2)
    ch_sections = re.split(r"Channel:\s*(\d+)", stderr_text)
    found_ch = 0
    for idx in range(1, len(ch_sections) - 1, 2):
        ch_num = int(ch_sections[idx])
        ch_blk = ch_sections[idx + 1].split("Overall")[0]
        found_ch = max(found_ch, ch_num)
        if ch_num in (1, 2):
            m_cpk = _RE_PEAK_LEVEL.search(ch_blk)
            m_crms = _RE_RMS_LEVEL.search(ch_blk)
            m_ccnt = _RE_FLAT_COUNT.search(ch_blk)
            m_cflat = _RE_FLAT_FACTOR.search(ch_blk)
            pk_val: Optional[float] = None
            if m_cpk and m_cpk.group(1) != "-inf":
                pk_val = round(float(m_cpk.group(1)), 2)
                out[f"ch{ch_num}_peak_db"] = pk_val
            if m_crms and m_crms.group(1) != "-inf":
                out[f"ch{ch_num}_rms_db"] = round(float(m_crms.group(1)), 2)
            # Full-scale peak count (at >= -0.01 dBFS with flat runs or >=2 full-scale hits)
            if pk_val is not None and pk_val >= -0.01 and m_ccnt:
                cnt_val = int(m_ccnt.group(1))
                flat_val = float(m_cflat.group(1)) if m_cflat else 0.0
                if flat_val > 0.0 or cnt_val >= 2:
                    out[f"ch{ch_num}_clipped"] = cnt_val
    if found_ch > 0:
        out["channels"] = found_ch

    # Parse Overall section of astats
    overall_idx = stderr_text.rfind("Overall")
    astats_block = stderr_text[overall_idx:] if overall_idx != -1 else stderr_text

    if not out["total_samples"]:
        m_ns = re.search(r"Number of samples:\s*(\d+)", astats_block)
        if m_ns:
            out["total_samples"] = int(m_ns.group(1))

    m_dc = _RE_DC_OFFSET.search(astats_block)
    if m_dc:
        out["dc_offset"] = round(abs(float(m_dc.group(1))), 5)

    m_pk = _RE_PEAK_LEVEL.search(astats_block)
    if m_pk and m_pk.group(1) != "-inf":
        out["sample_peak_dbfs"] = round(float(m_pk.group(1)), 2)

    m_rms = _RE_RMS_LEVEL.search(astats_block)
    if m_rms and m_rms.group(1) != "-inf":
        out["rms_level_dbfs"] = round(float(m_rms.group(1)), 2)
    if m_pk and m_rms and m_pk.group(1) != "-inf" and m_rms.group(1) != "-inf":
        out["crest_factor_db"] = round(float(m_pk.group(1)) - float(m_rms.group(1)), 1)
    else:
        m_cr = _RE_CREST.search(astats_block)
        if m_cr:
            cr_lin = float(m_cr.group(1))
            if cr_lin > 0:
                out["crest_factor_db"] = round(20.0 * math.log10(cr_lin), 1)

    # Combine per-channel clipping counts (or fallback to Overall flat-top peaks)
    ch_clips = int(out["ch1_clipped"]) + int(out["ch2_clipped"])
    if ch_clips > 0:
        out["clipped_samples"] = ch_clips
    else:
        m_flat = _RE_FLAT_FACTOR.search(astats_block)
        m_cnt = _RE_FLAT_COUNT.search(astats_block)
        peak_dbfs = out["sample_peak_dbfs"]
        if (
            isinstance(peak_dbfs, float)
            and peak_dbfs >= -0.05
            and m_flat
            and float(m_flat.group(1)) >= 1.5
            and m_cnt
        ):
            out["clipped_samples"] = int(m_cnt.group(1))

    # Compute TT-DR & Phase Correlation from stdout 11.025 kHz stereo PCM
    if proc.stdout:
        dr_phase = _compute_dr_and_phase_from_pcm(proc.stdout, sr=11025)
        out.update(dr_phase)

    return out


# ---------------------------------------------------------------------------
# Verdict & Scoring Engine
# ---------------------------------------------------------------------------


def _classify_result(res: AudioQualityResult) -> None:
    """Populate verdict, severity, quality_score, summary, details, and flags."""
    flags: list[str] = []
    details: list[str] = []
    score = 100

    # 1. File Integrity
    if res.integrity_status == "Corrupt":
        flags.append("corrupt")
        details.append(f"Integrity FAILED: {res.integrity_errors or 'Stream decode error detected.'}")
        score -= 60
    elif res.integrity_status == "OK (No MD5)":
        flags.append("md5_missing")
        details.append("FLAC frames decoded cleanly, but embedded MD5 checksum is unset (all zeros).")
        score -= 4
    elif res.integrity_status == "OK":
        details.append("Bit-perfect integrity verified (zero decode errors).")

    # 2. Spectral Authenticity / Upsampling
    cutoff_khz = res.cutoff_hz / 1000.0
    nyq_khz = res.nyquist_hz / 1000.0
    drop = res.shelf_drop_db

    is_likely_transcode = False
    is_fake_hires = False
    is_natural_rolloff = False
    is_suspect_spec = False

    if res.is_dsd:
        details.append(
            f"1-bit DSD stream ({res.sample_rate / 1_000_000:.2f} MHz). "
            "Ultrasonic noise-shaping above ~24 kHz is normal for DSD."
        )
    elif res.is_lossless and res.cutoff_hz > 0:
        # Check for lossy transcode brickwall inside lossless container
        if cutoff_khz < 17.2 and drop >= 16.0:
            is_likely_transcode = True
            est = "~128 kbps MP3/AAC" if cutoff_khz < 16.6 else "~160 kbps MP3/AAC"
            details.append(
                f"Sharp {drop:.1f} dB brickwall cutoff at {cutoff_khz:.1f} kHz inside lossless "
                f"{res.fmt} — strongly indicates a {est} transcode."
            )
        elif cutoff_khz < 19.2 and drop >= 18.0:
            is_likely_transcode = True
            details.append(
                f"Sharp {drop:.1f} dB brickwall shelf at {cutoff_khz:.1f} kHz inside lossless "
                f"{res.fmt} — strongly indicates a ~192 kbps lossy transcode."
            )
        elif cutoff_khz < 20.6 and drop >= 21.0:
            is_likely_transcode = True
            details.append(
                f"Sharp {drop:.1f} dB brickwall shelf at {cutoff_khz:.1f} kHz inside lossless "
                f"{res.fmt} — characteristic of a 256–320 kbps MP3/AAC transcode."
            )
        elif res.sample_rate >= 88200 and cutoff_khz <= 26.0 and (drop >= 14.0 or res.ultrasonic_db < -88.0):
            is_fake_hires = True
            src_rate = "44.1 kHz" if cutoff_khz <= 23.0 else "44.1/48 kHz"
            details.append(
                f"Hi-Res {res.sample_rate / 1000:.1f} kHz container has no real ultrasonic content "
                f"(cutoff {cutoff_khz:.1f} kHz, drop {drop:.1f} dB) — likely upsampled from {src_rate}."
            )
        elif cutoff_khz < 18.5 and drop < 16.0:
            is_natural_rolloff = True
            details.append(
                f"Gradual high-frequency roll-off near {cutoff_khz:.1f} kHz (gentle {drop:.1f} dB slope, "
                "no brickwall shelf) — typical of vintage analog, acoustic, or warm vinyl masters."
            )
        elif cutoff_khz < 20.6 and drop >= 14.0:
            is_suspect_spec = True
            details.append(
                f"Moderate {drop:.1f} dB spectral drop near {cutoff_khz:.1f} kHz — inspect spectrogram to confirm."
            )
        else:
            has_forensic_pat = bool(
                res.lossy_pattern_codec and res.lossy_pattern_strength >= 15.0
            )
            if has_forensic_pat:
                details.append(
                    f"No sharp spectral brickwall cutoff detected (energy extends to {cutoff_khz:.1f} kHz), "
                    "but forensic frame-pattern analysis flagged this track."
                )
            elif res.sample_rate >= 88200:
                details.append(
                    f"Genuine Hi-Res ultrasonic bandwidth extending to {cutoff_khz:.1f} kHz "
                    f"(Nyquist {nyq_khz:.1f} kHz)."
                )
            else:
                details.append(
                    f"Full CD-quality lossless bandwidth verified up to {cutoff_khz:.1f} kHz "
                    f"(Nyquist {nyq_khz:.1f} kHz)."
                )
    elif not res.is_lossless and res.cutoff_hz > 0:
        details.append(
            f"Lossy {res.fmt} ({res.bitrate} kbps) — measured spectral bandwidth: {cutoff_khz:.1f} kHz."
        )
        if cutoff_khz < 15.5:
            flags.append("low_bandwidth")
            details.append("Low upper bandwidth (<15.5 kHz) typical of low-bitrate lossy encoding.")
            score -= 15

    if is_likely_transcode:
        flags.append("transcode")
        score -= 45

    # 2b. Forensic MDCT Frame-Pattern Check (MP3 576-sample / AAC 1024-sample)
    if res.is_lossless and not res.is_dsd and res.lossy_pattern_codec:
        if res.lossy_pattern_strength >= 15.0:
            is_likely_transcode = True
            if "transcode" not in flags:
                flags.append("transcode")
                score -= 45
            flags.append("lossy_pattern")
            details.append(
                f"Forensic frame pattern of {res.lossy_pattern_codec} detected across the audio "
                f"(pattern strength {res.lossy_pattern_strength:.1f}, threshold 15.0) — "
                "this lossless file was transcoded from a lossy source."
            )
        elif res.lossy_pattern_strength >= 11.0:
            is_suspect_spec = True
            flags.append("lossy_pattern_weak")
            details.append(
                f"Weak {res.lossy_pattern_codec} periodic frame hint "
                f"(strength {res.lossy_pattern_strength:.1f}) — inspect spectrogram or run Null Test."
            )
    if is_fake_hires:
        flags.append("fake_hires")
        score -= 28
    if is_natural_rolloff:
        flags.append("natural_rolloff")
        score -= 5
    if is_suspect_spec:
        flags.append("suspect_cutoff")
        score -= 18

    # 3. True Bit-Depth Check
    is_fake_24bit = False
    if res.is_lossless and not res.is_dsd and res.bit_depth >= 24 and 0 < res.effective_bit_depth <= 16:
        is_fake_24bit = True
        flags.append("fake_24bit")
        details.append(
            f"Fake {res.bit_depth}-bit: lowest {res.bit_depth - 16} bits are 100% zero-padded "
            "(actual audio resolution is 16-bit)."
        )
        score -= 22
    elif res.is_lossless and not res.is_dsd and res.bit_depth >= 24 and res.effective_bit_depth > 16:
        details.append(f"Effective bit-depth verified: {res.bit_depth_note}.")

    # 4. Mastering & Signal Diagnostics
    is_clipped_or_low_dr = False
    if res.dr_score is not None:
        dr_int = int(round(res.dr_score))
        if dr_int <= 6:
            flags.append("low_dr")
            is_clipped_or_low_dr = True
            details.append(f"Heavy loudness-war compression: DR{dr_int} ({res.dr_score:.1f} dB).")
            score -= 16
        elif dr_int <= 8:
            details.append(f"Moderately compressed modern master: DR{dr_int} ({res.dr_score:.1f} dB).")
            score -= 5
        elif dr_int >= 12:
            details.append(f"Excellent dynamic range: DR{dr_int} ({res.dr_score:.1f} dB).")
        else:
            details.append(f"Healthy dynamic range: DR{dr_int} ({res.dr_score:.1f} dB).")

    if res.true_peak_dbtp is not None and res.true_peak_dbtp > 0.5:
        flags.append("clipped")
        is_clipped_or_low_dr = True
        details.append(
            f"Inter-sample clipping detected: True Peak {res.true_peak_dbtp:+.2f} dBTP (> +0.5 dBTP)."
        )
        score -= 12
    elif res.clipped_samples >= 50:
        flags.append("clipped")
        is_clipped_or_low_dr = True
        details.append(f"Digital flat-top clipping detected ({res.clipped_samples} clipped peaks).")
        score -= 12

    if res.dc_offset is not None and res.dc_offset > 0.005:
        flags.append("dc_offset")
        details.append(f"Elevated DC offset ({res.dc_offset:.4f}).")
        score -= 5

    if res.is_dual_mono and res.channels >= 2:
        flags.append("fake_stereo")
        details.append("Dual-Mono / Fake Stereo: Left and Right channels are virtually identical.")
        score -= 4
    elif res.phase_correlation is not None and res.phase_correlation < 0.0:
        flags.append("phase_issue")
        details.append(
            f"Out-of-phase stereo signal (correlation {res.phase_correlation:+.2f}) — may cancel in mono."
        )
        score -= 10

    if res.lr_balance_db is not None and abs(res.lr_balance_db) >= 2.5:
        flags.append("lr_imbalance")
        side = "Left" if res.lr_balance_db > 0 else "Right"
        details.append(f"Channel imbalance: {side} is {abs(res.lr_balance_db):.1f} dB louder.")
        score -= 5

    if res.abrupt_ending:
        flags.append("abrupt_ending")
        details.append(
            "Abrupt ending detected (audio stays loud > -14 dBFS right to the final millisecond) — "
            "possible truncated or incomplete download."
        )
        score -= 8

    if res.leading_silence_sec >= 10.0 or res.trailing_silence_sec >= 10.0:
        flags.append("excessive_silence")
        details.append(
            f"Excessive digital silence detected (leading {res.leading_silence_sec:.1f}s, "
            f"trailing {res.trailing_silence_sec:.1f}s)."
        )
        score -= 4

    # Final Verdict Priority
    if res.integrity_status == "Corrupt":
        res.verdict = "Corrupt"
        res.summary = res.integrity_errors or "Decode / integrity error"
    elif is_likely_transcode:
        res.verdict = "Likely Transcode"
        if "lossy_pattern" in flags and res.lossy_pattern_codec:
            res.summary = f"{res.lossy_pattern_codec} pattern (strength {res.lossy_pattern_strength:.1f})"
        else:
            res.summary = f"Brickwall at {cutoff_khz:.1f} kHz (-{drop:.0f} dB)"
    elif is_fake_hires:
        res.verdict = "Fake Hi-Res"
        extra = " + 16-bit padded" if is_fake_24bit else ""
        res.summary = f"Cutoff {cutoff_khz:.1f} kHz in {res.sample_rate / 1000:.1f} kHz{extra}"
    elif is_fake_24bit:
        res.verdict = "Fake 24-bit"
        res.summary = f"16-bit zero-padded in {res.bit_depth}-bit"
    elif is_suspect_spec:
        res.verdict = "Suspect"
        res.summary = f"Cutoff near {cutoff_khz:.1f} kHz — inspect spectrogram"
    elif is_clipped_or_low_dr:
        res.verdict = "Clipped / Low DR"
        parts = []
        if "low_dr" in flags and res.dr_score is not None:
            parts.append(f"DR{int(round(res.dr_score))}")
        if "clipped" in flags and res.true_peak_dbtp is not None:
            parts.append(f"TP {res.true_peak_dbtp:+.2f} dBTP")
        res.summary = ", ".join(parts) or "Loudness/clipping warning"
    elif is_natural_rolloff:
        res.verdict = "Natural Roll-off"
        res.summary = f"Soft roll-off ~{cutoff_khz:.1f} kHz (vintage/acoustic)"
    elif res.is_dsd:
        res.verdict = "DSD (OK)"
        res.summary = "DSD stream intact"
    elif res.cutoff_hz <= 0.0 and not res.psd_freqs_hz:
        res.verdict = "Suspect"
        res.summary = "No spectral data (silent or unreadable)"
        flags.append("no_spectrum")
        details.append("No audio spectrum could be extracted — track may be completely silent or unreadable.")
        score = min(score, 50)
    elif not res.is_lossless:
        res.verdict = "Lossy (OK)"
        res.summary = f"{res.bitrate} kbps, {cutoff_khz:.1f} kHz bandwidth"
    elif res.is_hires or res.sample_rate >= 88200 or res.bit_depth >= 24:
        res.verdict = "Genuine Hi-Res"
        res.summary = f"Verified up to {cutoff_khz:.1f} kHz"
    else:
        res.verdict = "Genuine Lossless"
        res.summary = f"Verified up to {cutoff_khz:.1f} kHz"

    res.severity = VERDICT_SEVERITY.get(res.verdict, 0)
    res.quality_score = max(0, min(100, score))
    res.flags = flags
    res.details = details


# ---------------------------------------------------------------------------
# Public Single-Track Analysis Entry Point
# ---------------------------------------------------------------------------


def analyze_track_quality(
    track: Track,
    scan_mode: str = "full",
    stage_cb: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> AudioQualityResult:
    """Analyze a single Track for spectral authenticity, bit-depth, mastering & integrity."""
    ext = Path(track.abs_path).suffix.lower()
    is_dsd = ext in DSD_EXTENSIONS or track.fmt.upper() in ("DSD", "DSF", "DFF")

    res = AudioQualityResult(
        abs_path=track.abs_path,
        title=track.title or Path(track.abs_path).stem,
        artist=track.artist or track.album_artist,
        album=track.album,
        fmt=track.fmt,
        is_lossless=track.is_lossless,
        is_hires=track.is_hires,
        is_dsd=is_dsd,
        sample_rate=track.sample_rate,
        bit_depth=track.bit_depth,
        bitrate=track.bitrate,
        duration=track.duration,
        size=track.size,
        scan_mode=scan_mode,
    )

    if not os.path.exists(track.abs_path):
        res.verdict = "Error"
        res.severity = 5
        res.quality_score = 0
        res.integrity_status = "Missing"
        res.summary = "File not found on disk"
        res.details = [f"File does not exist: {track.abs_path}"]
        return res

    if not _find_quality_binary("ffmpeg"):
        res.verdict = "Error"
        res.severity = 5
        res.quality_score = 0
        res.integrity_status = "No ffmpeg"
        res.summary = "ffmpeg is required for audio analysis"
        res.details = ["Install ffmpeg and ensure it is on your system PATH."]
        return res

    # 1. Spectral Cutoff & PSD
    if cancel_check is not None and cancel_check():
        return res
    if stage_cb is not None:
        stage_cb("Spectral...")
    spec = analyze_spectrum(
        track.abs_path,
        sample_rate=track.sample_rate,
        duration=track.duration,
        is_dsd=is_dsd,
        cancel_check=cancel_check,
    )
    res.nyquist_hz = float(spec["nyquist_hz"])
    res.cutoff_hz = float(spec["cutoff_hz"])
    res.shelf_drop_db = float(spec["shelf_drop_db"])
    res.ultrasonic_db = float(spec["ultrasonic_db"])
    res.psd_freqs_hz = tuple(spec["psd_freqs_hz"])  # type: ignore[arg-type]
    res.psd_avg_db = tuple(spec["psd_avg_db"])  # type: ignore[arg-type]
    res.psd_peak_db = tuple(spec["psd_peak_db"])  # type: ignore[arg-type]

    # 2. Effective Bit-Depth
    if cancel_check is not None and cancel_check():
        return res
    if stage_cb is not None:
        stage_cb("Bit-Depth...")
    eff_bits, bit_note = analyze_effective_bit_depth(
        track.abs_path,
        reported_bit_depth=track.bit_depth,
        duration=track.duration,
        is_lossless=track.is_lossless,
        is_dsd=is_dsd,
        cancel_check=cancel_check,
    )
    res.effective_bit_depth = eff_bits
    res.bit_depth_note = bit_note

    # 3. Mastering & Full-Stream Integrity (in Full Audit mode)
    if scan_mode == "full":
        if cancel_check is not None and cancel_check():
            return res
        if stage_cb is not None:
            stage_cb("Mastering...")
        mast = analyze_mastering_and_integrity(
            track.abs_path, track.fmt, cancel_check=cancel_check
        )
        res.dr_score = mast["dr_score"]  # type: ignore[assignment]
        res.crest_factor_db = mast["crest_factor_db"]  # type: ignore[assignment]
        res.rms_level_dbfs = mast["rms_level_dbfs"]  # type: ignore[assignment]
        res.lufs_integrated = mast["lufs_integrated"]  # type: ignore[assignment]
        res.lra_lu = mast["lra_lu"]  # type: ignore[assignment]
        res.true_peak_dbtp = mast["true_peak_dbtp"]  # type: ignore[assignment]
        res.sample_peak_dbfs = mast["sample_peak_dbfs"]  # type: ignore[assignment]
        res.clipped_samples = int(mast["clipped_samples"])  # type: ignore[arg-type]
        res.dc_offset = mast["dc_offset"]  # type: ignore[assignment]
        res.lr_balance_db = mast["lr_balance_db"]  # type: ignore[assignment]
        res.phase_correlation = mast["phase_correlation"]  # type: ignore[assignment]
        res.is_dual_mono = bool(mast["is_dual_mono"])
        res.channels = int(mast["channels"])  # type: ignore[arg-type]
        res.total_samples = int(mast["total_samples"])  # type: ignore[arg-type]
        res.ch1_peak_db = mast["ch1_peak_db"]  # type: ignore[assignment]
        res.ch1_rms_db = mast["ch1_rms_db"]  # type: ignore[assignment]
        res.ch1_dr = mast["ch1_dr"]  # type: ignore[assignment]
        res.ch1_clipped = int(mast["ch1_clipped"])  # type: ignore[arg-type]
        res.ch2_peak_db = mast["ch2_peak_db"]  # type: ignore[assignment]
        res.ch2_rms_db = mast["ch2_rms_db"]  # type: ignore[assignment]
        res.ch2_dr = mast["ch2_dr"]  # type: ignore[assignment]
        res.ch2_clipped = int(mast["ch2_clipped"])  # type: ignore[arg-type]
        res.flac_md5 = str(mast["flac_md5"])
        res.leading_silence_sec = float(mast["leading_silence_sec"])
        res.trailing_silence_sec = float(mast["trailing_silence_sec"])
        res.abrupt_ending = bool(mast["abrupt_ending"])
        res.integrity_status = str(mast["integrity_status"])
        res.integrity_errors = str(mast["integrity_errors"])

        # 4. Forensic MDCT Frame-Pattern Check (MP3 576 / AAC 1024) on lossless PCM
        if track.is_lossless and not is_dsd:
            if cancel_check is not None and cancel_check():
                return res
            if stage_cb is not None:
                stage_cb("Forensic...")
            pat_codec, pat_strength = analyze_lossy_frame_pattern(
                track.abs_path,
                sample_rate=track.sample_rate or 44100,
                duration=track.duration or 0,
                cutoff_hz=res.cutoff_hz,
                cancel_check=cancel_check,
            )
            res.lossy_pattern_codec = pat_codec
            res.lossy_pattern_strength = pat_strength
    else:
        res.integrity_status = "Skipped (Fast)"

    _classify_result(res)
    return res


# ---------------------------------------------------------------------------
# On-Demand High-Res Spectrogram Renderer (in-memory PNG via ffmpeg)
# ---------------------------------------------------------------------------


def render_spectrogram_png(
    file_path: str,
    width: int = 1200,
    height: int = 460,
    colormap: str = "magma",
    freq_scale: str = "lin",
    channel: str = "combined",
    sample_rate: int = 0,
    is_dsd: bool = False,
) -> tuple[bytes, float]:
    """Render a spectrogram PNG in memory via ffmpeg showspectrumpic.

    Returns ``(png_bytes, nyquist_hz)``.
    """
    ffmpeg_bin = _find_quality_binary("ffmpeg")
    if not ffmpeg_bin or not os.path.exists(file_path):
        return b"", 22050.0

    # Cap DSD/DXD resample so frequency axis is readable & fast
    filters: list[str] = []
    if channel == "ch1":
        filters.append("pan=mono|c0=FL")
    elif channel == "ch2":
        filters.append("pan=mono|c0=FR")

    if is_dsd:
        filters.append("aresample=88200")
        nyquist = 44100.0
    elif sample_rate > 192000:
        filters.append("aresample=192000")
        nyquist = 96000.0
    else:
        nyquist = (sample_rate / 2.0) if sample_rate >= 8000 else 22050.0

    cmap = (
        colormap
        if colormap in {"magma", "intensity", "plasma", "fiery", "viridis", "cool"}
        else "magma"
    )
    fscale = "log" if freq_scale == "log" else "lin"
    filters.append(
        f"showspectrumpic=s={width}x{height}:mode=combined:color={cmap}:"
        f"scale=log:fscale={fscale}:legend=0:drange=105"
    )

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-i",
        file_path,
        "-vn",
        "-lavfi",
        ",".join(filters),
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            creationflags=SUBPROCESS_FLAGS,
        )
        if proc.returncode == 0 and proc.stdout.startswith(b"\x89PNG"):
            return proc.stdout, nyquist
    except Exception:
        pass
    return b"", nyquist


# ---------------------------------------------------------------------------
# Report Export Helpers (CSV / HTML)
# ---------------------------------------------------------------------------


def export_quality_report_csv(results: list[AudioQualityResult], out_path: str) -> None:
    import csv

    headers = [
        "Verdict",
        "Score",
        "Title",
        "Artist",
        "Album",
        "Format",
        "Sample Rate (Hz)",
        "Bit Depth",
        "Effective Bits",
        "Cutoff (kHz)",
        "Shelf Drop (dB)",
        "DR",
        "LUFS",
        "LRA (LU)",
        "True Peak (dBTP)",
        "Clipped Samples",
        "DC Offset",
        "Phase Corr",
        "Integrity",
        "Summary",
        "Path",
    ]
    with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in results:
            w.writerow([
                r.verdict,
                r.quality_score,
                r.title,
                r.artist,
                r.album,
                r.fmt,
                r.sample_rate,
                r.bit_depth,
                r.effective_bit_depth,
                f"{r.cutoff_khz:.1f}" if r.cutoff_hz else "",
                f"{r.shelf_drop_db:.1f}" if r.cutoff_hz else "",
                f"DR{int(round(r.dr_score))}" if r.dr_score is not None else "",
                f"{r.lufs_integrated:.1f}" if r.lufs_integrated is not None else "",
                f"{r.lra_lu:.1f}" if r.lra_lu is not None else "",
                f"{r.true_peak_dbtp:+.2f}" if r.true_peak_dbtp is not None else "",
                r.clipped_samples,
                f"{r.dc_offset:.5f}" if r.dc_offset is not None else "",
                f"{r.phase_correlation:+.3f}" if r.phase_correlation is not None else "",
                r.integrity_status,
                r.summary,
                r.abs_path,
            ])


def export_quality_report_html(results: list[AudioQualityResult], out_path: str) -> None:
    import html as _html

    total = len(results)
    problems = sum(1 for r in results if r.is_problem)
    clean = total - problems
    dr_vals = [r.dr_score for r in results if r.dr_score is not None]
    lufs_vals = [r.lufs_integrated for r in results if r.lufs_integrated is not None]
    avg_bits = []
    if dr_vals:
        avg_bits.append(f"Avg DR: <b>DR{int(round(sum(dr_vals) / len(dr_vals)))}</b>")
    if lufs_vals:
        avg_bits.append(f"Avg Loudness: <b>{sum(lufs_vals) / len(lufs_vals):.1f} LUFS</b>")
    avg_html = (" &nbsp;|&nbsp; " + " &nbsp;|&nbsp; ".join(avg_bits)) if avg_bits else ""

    def _badge_color(sev: int) -> str:
        if sev >= 4:
            return "#d32f2f"
        if sev == 3:
            return "#e65100"
        if sev == 2:
            return "#f9a825"
        if sev == 1:
            return "#1976d2"
        return "#2e7d32"

    rows_html: list[str] = []
    for r in results:
        c = _badge_color(r.severity)
        dr_s = f"DR{int(round(r.dr_score))}" if r.dr_score is not None else "—"
        tp_s = f"{r.true_peak_dbtp:+.2f} dBTP" if r.true_peak_dbtp is not None else "—"
        lufs_s = f"{r.lufs_integrated:.1f}" if r.lufs_integrated is not None else "—"
        cut_s = f"{r.cutoff_khz:.1f} kHz" if r.cutoff_hz else "—"
        bits_s = r.bit_depth_note or (f"{r.bit_depth}-bit" if r.bit_depth else "—")
        rows_html.append(
            f"<tr>"
            f"<td><span class='badge' style='background:{c}'>{_html.escape(r.verdict)}</span></td>"
            f"<td><b>{_html.escape(r.title)}</b><br><small>{_html.escape(r.artist)}</small></td>"
            f"<td>{_html.escape(r.fmt)} {r.sample_rate/1000:.1f}k</td>"
            f"<td>{cut_s}</td>"
            f"<td>{_html.escape(bits_s)}</td>"
            f"<td>{dr_s}</td>"
            f"<td>{tp_s}</td>"
            f"<td>{lufs_s}</td>"
            f"<td>{_html.escape(r.integrity_status)}</td>"
            f"<td>{_html.escape(r.summary)}</td>"
            f"</tr>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Riffle Audio Quality Report</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 24px; background: #14161a; color: #e6e8ec; }}
h1 {{ margin-bottom: 4px; }}
.stats {{ color: #9aa4b2; margin-bottom: 18px; }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
th, td {{ border-bottom: 1px solid #2b303a; padding: 8px 10px; text-align: left; vertical-align: top; }}
th {{ background: #1e222a; position: sticky; top: 0; }}
tr:hover {{ background: #1c2028; }}
.badge {{ display: inline-block; padding: 2px 8px; border-radius: 10px; color: #fff; font-weight: 600; font-size: 11px; white-space: nowrap; }}
small {{ color: #9aa4b2; }}
</style></head><body>
<h1>Riffle Audio Quality Report</h1>
<div class="stats">Total Checked: <b>{total}</b> &nbsp;|&nbsp; Clean: <b>{clean}</b> &nbsp;|&nbsp; Flagged / Issues: <b>{problems}</b>{avg_html}</div>
<table><thead><tr>
<th>Verdict</th><th>Track</th><th>Format</th><th>Cutoff</th><th>Bit-Depth</th><th>DR</th><th>True Peak</th><th>LUFS</th><th>Integrity</th><th>Notes</th>
</tr></thead><tbody>
{"".join(rows_html)}
</tbody></table></body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(doc)


# ---------------------------------------------------------------------------
# Background Qt Workers
# ---------------------------------------------------------------------------


class QualityScanWorker(QThread):
    """Parallel background worker that audits tracks and streams results live."""

    progress = pyqtSignal(int, int, str)  # done, total, current_label
    track_stage = pyqtSignal(str, str)  # abs_path, stage_label
    result_ready = pyqtSignal(object)  # AudioQualityResult
    finished_all = pyqtSignal(list, bool)  # list[AudioQualityResult], was_cancelled

    def __init__(
        self,
        tracks: list[Track],
        scan_mode: str = "full",
        max_workers: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self._tracks = list(tracks)
        self._scan_mode = scan_mode
        cpu = os.cpu_count() or 4
        self._max_workers = max(1, min(8, max_workers or max(1, cpu // 2)))
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        total = len(self._tracks)
        results: list[AudioQualityResult] = []
        if total == 0:
            self.finished_all.emit(results, False)
            return

        done = 0
        with ThreadPoolExecutor(max_workers=self._max_workers) as pool:
            future_map = {}
            for tr in self._tracks:
                if self._cancelled:
                    break
                p_str = tr.abs_path

                def _make_cb(path: str):
                    def _cb(stage: str) -> None:
                        if not self._cancelled:
                            self.track_stage.emit(path, stage)
                    return _cb

                fut = pool.submit(
                    analyze_track_quality,
                    tr,
                    self._scan_mode,
                    _make_cb(p_str),
                    lambda: self._cancelled,
                )
                future_map[fut] = tr

            for fut in as_completed(future_map):
                if self._cancelled:
                    for pending in future_map:
                        pending.cancel()
                    break
                tr = future_map[fut]
                try:
                    res = fut.result()
                except Exception as exc:
                    res = AudioQualityResult(
                        abs_path=tr.abs_path,
                        title=tr.title or Path(tr.abs_path).stem,
                        artist=tr.artist,
                        album=tr.album,
                        fmt=tr.fmt,
                        is_lossless=tr.is_lossless,
                        is_hires=tr.is_hires,
                        is_dsd=Path(tr.abs_path).suffix.lower() in DSD_EXTENSIONS,
                        sample_rate=tr.sample_rate,
                        bit_depth=tr.bit_depth,
                        bitrate=tr.bitrate,
                        duration=tr.duration,
                        size=tr.size,
                        verdict="Error",
                        severity=5,
                        quality_score=0,
                        summary=str(exc),
                        details=[str(exc)],
                    )
                if self._cancelled:
                    break
                done += 1
                results.append(res)
                self.result_ready.emit(res)
                self.progress.emit(done, total, res.title)

        self.finished_all.emit(results, self._cancelled)


class SpectrogramWorker(QThread):
    """On-demand background worker for rendering high-res spectrograms."""

    finished_image = pyqtSignal(str, str, str, str, bytes, float)  # path, cmap, fscale, ch, png, nyq

    def __init__(
        self,
        file_path: str,
        colormap: str = "magma",
        freq_scale: str = "lin",
        channel: str = "combined",
        sample_rate: int = 0,
        is_dsd: bool = False,
        width: int = 1200,
        height: int = 460,
        parent=None,
    ):
        super().__init__(parent)
        self._file_path = file_path
        self._colormap = colormap
        self._freq_scale = freq_scale
        self._channel = channel
        self._sample_rate = sample_rate
        self._is_dsd = is_dsd
        self._width = width
        self._height = height

    def run(self) -> None:
        png, nyq = render_spectrogram_png(
            self._file_path,
            width=self._width,
            height=self._height,
            colormap=self._colormap,
            freq_scale=self._freq_scale,
            channel=self._channel,
            sample_rate=self._sample_rate,
            is_dsd=self._is_dsd,
        )
        self.finished_image.emit(
            self._file_path,
            self._colormap,
            self._freq_scale,
            self._channel,
            png,
            nyq,
        )


# ---------------------------------------------------------------------------
# Forensic MDCT Frame-Pattern Detector (MP3 576-sample / AAC 1024-sample)
# ---------------------------------------------------------------------------


def _goertzel_power(seq: list[float], k_idx: int, n: int) -> float:
    """Fast O(N) Goertzel DFT power at bin k_idx (zero trig inside inner loop)."""
    coeff = 2.0 * math.cos(2.0 * math.pi * k_idx / n)
    s1 = 0.0
    s2 = 0.0
    for v in seq:
        s0 = v + coeff * s1 - s2
        s2 = s1
        s1 = s0
    return max(0.0, s1 * s1 + s2 * s2 - coeff * s1 * s2)


def analyze_lossy_frame_pattern(
    file_path: str,
    sample_rate: int = 44100,
    duration: int = 0,
    cutoff_hz: float = 0.0,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> tuple[str, float]:
    """Detect periodic MDCT block-boundary fingerprints (MP3 576 / AAC 1024).

    Scans the full track (up to 10 min) in a single lightweight streaming pass
    using ``hop=64`` (exact divisor of both 576 and 1024) and smart band selection
    (16.5 kHz+ sfb21 band when cutoff >= 17.5 kHz, else 12 kHz+).
    Returns ``(codec_label, pattern_strength)``.
    """
    ffmpeg_bin = _find_quality_binary("ffmpeg")
    if not ffmpeg_bin or not os.path.exists(file_path):
        return "", 0.0

    sr = sample_rate if 32000 <= sample_rate <= 96000 else 44100
    dur_sec = min(600.0, float(duration)) if duration > 0 else 300.0
    if cutoff_hz <= 0.0 or cutoff_hz >= 17500.0:
        hp_freq = min(16500, int(sr * 0.375))
    else:
        hp_freq = min(12000, int(sr * 0.27))

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-t",
        f"{dur_sec:.1f}",
        "-i",
        file_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sr),
        "-af",
        f"highpass=f={hp_freq},highpass=f={hp_freq}",
        "-f",
        "f32le",
        "-",
    ]
    hop = 64  # Exact divisor of both 576 (9 hops) and 1024 (16 hops)
    hop_bytes = hop * 4
    chunk_bytes = hop_bytes * 512  # 128 KiB per chunk (constant RAM)
    env: list[float] = []
    proc: Optional[subprocess.Popen] = None
    stop_watch = threading.Event()
    aborted = [False]
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=SUBPROCESS_FLAGS,
        )
        leftover = b""
        deadline = time.monotonic() + 45.0

        def _watchdog() -> None:
            while not stop_watch.wait(0.15):
                if (cancel_check is not None and cancel_check()) or time.monotonic() > deadline:
                    aborted[0] = True
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    return

        watcher = threading.Thread(target=_watchdog, daemon=True)
        watcher.start()
        assert proc.stdout is not None
        while True:
            if aborted[0] or (cancel_check is not None and cancel_check()) or time.monotonic() > deadline:
                aborted[0] = True
                proc.terminate()
                return "", 0.0
            data = proc.stdout.read(chunk_bytes)
            if not data:
                break
            if aborted[0]:
                return "", 0.0
            buf = leftover + data
            usable = (len(buf) // hop_bytes) * hop_bytes
            leftover = buf[usable:]
            if usable <= 0:
                continue
            arr = array.array("f")
            arr.frombytes(buf[:usable])
            if sys.byteorder != "little":
                arr.byteswap()
            n_chunk_hops = usable // hop_bytes
            for h in range(n_chunk_hops):
                s = h * hop
                e = 1e-12
                for i in range(s, s + hop, 4):
                    v = arr[i]
                    if math.isfinite(v):
                        e += v * v
                env.append(math.log(e))
        proc.wait(timeout=5)
    except Exception:
        return "", 0.0
    finally:
        stop_watch.set()
        if proc is not None:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=2)
                    except Exception:
                        pass
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass

    n_hops = len(env)
    if n_hops < 300:
        return "", 0.0

    best_codec = ""
    best_strength = 0.0
    nbr_offsets = (-10, -9, -8, -7, -6, -5, -4, -3, 3, 4, 5, 6, 7, 8, 9, 10)

    periods: list[tuple[str, int]] = [
        ("MP3 (576-sample)", 576),
        ("AAC (1024-sample)", 1024),
    ]
    if sr == 48000:
        periods.append(("Opus (960-sample)", 960))

    for label, period in periods:
        p_hops = period // hop
        n_blocks = n_hops // p_hops
        if n_blocks < 30:
            continue
        n_len = n_blocks * p_hops
        seg = env[:n_len]
        mean = sum(seg) / n_len
        seg = [x - mean for x in seg]

        codec_best = 0.0
        for harm in (1, 2, 3, 4):
            k0 = harm * n_blocks
            if k0 <= 12 or k0 >= n_len // 2 - 12:
                continue
            pk = _goertzel_power(seg, k0, n_len)
            nbrs = [_goertzel_power(seg, k0 + o, n_len) for o in nbr_offsets]
            med = sorted(nbrs)[len(nbrs) // 2] or 1e-20
            ratio = pk / med
            if ratio > codec_best:
                codec_best = ratio

        if codec_best > best_strength:
            best_strength = codec_best
            best_codec = label

    best_strength = round(best_strength, 1)
    if best_strength < 11.0:
        return "", best_strength
    return best_codec, best_strength


# ---------------------------------------------------------------------------
# Null Test (Sample-Aligned A - B Audio Comparison)
# ---------------------------------------------------------------------------


@dataclass
class NullTestResult:
    path_a: str
    path_b: str
    verdict: str  # "Bit-Identical", "Lossy / Subtle Difference", "Same Master (Level/EQ Shift)", "Different Master / Recording", "Error"
    offset_samples: int = 0
    offset_ms: float = 0.0
    sample_rate: int = 44100
    diff_rms_db: float = -120.0
    diff_peak_db: float = -120.0
    correlation: float = 0.0
    bit_identical: bool = False
    summary: str = ""
    diff_spec_png: bytes = b""
    eval_duration_sec: float = 0.0
    error: str = ""


def _decode_stereo_f32(file_path: str, sr: int = 44100, dur_sec: float = 90.0) -> array.array:
    ffmpeg_bin = _find_quality_binary("ffmpeg") or "ffmpeg"
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-t",
        f"{dur_sec:.1f}",
        "-i",
        file_path,
        "-vn",
        "-ac",
        "2",
        "-ar",
        str(sr),
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=45,
        creationflags=SUBPROCESS_FLAGS,
    )
    arr = array.array("f")
    n = len(proc.stdout) // 4
    if n > 0:
        arr.frombytes(proc.stdout[: n * 4])
        if sys.byteorder != "little":
            arr.byteswap()
    return arr


def run_null_test(path_a: str, path_b: str, sr: int = 44100) -> NullTestResult:
    """Align two audio files to exact sample lag and compute A - B null test."""
    ffmpeg_bin = _find_quality_binary("ffmpeg")
    if not ffmpeg_bin:
        return NullTestResult(path_a, path_b, "Error", error="ffmpeg not found on PATH.")
    if not os.path.exists(path_a) or not os.path.exists(path_b):
        return NullTestResult(path_a, path_b, "Error", error="One or both files do not exist.")

    try:
        a = _decode_stereo_f32(path_a, sr=sr, dur_sec=60.0)
        b = _decode_stereo_f32(path_b, sr=sr, dur_sec=60.0)
    except Exception as exc:
        return NullTestResult(path_a, path_b, "Error", error=str(exc))

    na = len(a) // 2
    nb = len(b) // 2
    if na < sr or nb < sr:
        return NullTestResult(path_a, path_b, "Error", error="Audio too short for Null Test.")

    # Fast path: check exact lag=0 first (instant for bit-identical non-silent files!)
    overlap0 = min(na, nb)
    eval0 = min(overlap0, sr * 25)
    same_peak = 0.0
    sig_peak = 0.0
    for i in range(0, eval0 * 2, 4):
        dl = abs(a[i] - b[i])
        dr = abs(a[i + 1] - b[i + 1])
        d = dl if dl >= dr else dr
        if d > same_peak:
            same_peak = d
            if same_peak > 1e-5:
                break
        al = abs(a[i])
        ar = abs(a[i + 1])
        sp = al if al >= ar else ar
        if sp > sig_peak:
            sig_peak = sp

    if same_peak <= 1e-5 and sig_peak > 1e-5:
        best_fine_lag = 0
    else:
        # 2-stage coarse-to-fine alignment (±1.5s) using a 2-second active anchor
        anchor = min(max(0, min(na, nb) // 5), max(0, min(na, nb) - sr * 3))
        win_len = min(sr * 2, min(na, nb) - anchor)
        max_lag = min(int(sr * 1.5), max(0, min(na, nb) - win_len - 1))

        # Stage 1: Coarse search (stride 128 samples ~ 2.9 ms, always include 0)
        stride_c = 128
        best_lag = 0
        best_corr = -1e18
        coarse_lags = [0] + [lg for lg in range(-max_lag, max_lag + 1, stride_c) if lg != 0]
        for lag in coarse_lags:
            sa = anchor if lag >= 0 else anchor - lag
            sb = anchor + lag if lag >= 0 else anchor
            if sa < 0 or sb < 0 or sa + win_len > na or sb + win_len > nb:
                continue
            dot = 0.0
            for i in range(0, win_len, 32):
                va = a[(sa + i) * 2] + a[(sa + i) * 2 + 1]
                vb = b[(sb + i) * 2] + b[(sb + i) * 2 + 1]
                dot += va * vb
            if dot > best_corr:
                best_corr = dot
                best_lag = lag

        # Stage 2: Fine exact 1-sample search around best_lag (±144 samples)
        fine_lo = max(-max_lag, best_lag - stride_c - 16)
        fine_hi = min(max_lag, best_lag + stride_c + 16)
        best_fine_lag = best_lag
        best_fine_corr = -1e18
        fine_len = min(win_len, sr)
        for lag in range(fine_lo, fine_hi + 1):
            sa = anchor if lag >= 0 else anchor - lag
            sb = anchor + lag if lag >= 0 else anchor
            if sa < 0 or sb < 0 or sa + fine_len > na or sb + fine_len > nb:
                continue
            dot = 0.0
            for i in range(0, fine_len, 8):
                va = a[(sa + i) * 2] + a[(sa + i) * 2 + 1]
                vb = b[(sb + i) * 2] + b[(sb + i) * 2 + 1]
                dot += va * vb
            if dot > best_fine_corr:
                best_fine_corr = dot
                best_fine_lag = lag

    # Compute exact sample-by-sample difference over overlapping aligned region
    sa = 0 if best_fine_lag >= 0 else -best_fine_lag
    sb = best_fine_lag if best_fine_lag >= 0 else 0
    overlap = min(na - sa, nb - sb)
    if overlap < sr // 2:
        return NullTestResult(path_a, path_b, "Error", error="Could not align overlapping audio.")

    sum_diff_sq = 0.0
    max_diff = 0.0
    sum_a2 = 0.0
    sum_b2 = 0.0
    sum_ab = 0.0
    # Evaluate up to 30s of aligned stereo audio (subsample step=1 for exact peak/RMS!)
    eval_frames = min(overlap, sr * 25)
    ia0 = sa * 2
    ib0 = sb * 2
    for i in range(eval_frames * 2):
        va = a[ia0 + i]
        vb = b[ib0 + i]
        d = va - vb
        ad = abs(d)
        if ad > max_diff:
            max_diff = ad
        sum_diff_sq += d * d
        sum_a2 += va * va
        sum_b2 += vb * vb
        sum_ab += va * vb

    n_vals = max(1, eval_frames * 2)
    diff_rms = math.sqrt(sum_diff_sq / n_vals)
    diff_rms_db = round(20.0 * math.log10(diff_rms), 2) if diff_rms > 1e-7 else -140.0
    diff_peak_db = round(20.0 * math.log10(max_diff), 2) if max_diff > 1e-7 else -140.0
    denom = math.sqrt(sum_a2 * sum_b2)
    corr = round(max(-1.0, min(1.0, sum_ab / denom)), 5) if denom > 1e-12 else 0.0
    offset_ms = round((best_fine_lag / sr) * 1000.0, 2)

    has_signal = denom > 1e-12
    bit_identical = has_signal and (diff_rms_db <= -96.0 or diff_peak_db <= -90.0)
    if not has_signal:
        verdict = "Error"
        summary = "Both files are completely silent in the evaluated window — cannot verify identity."
    elif bit_identical:
        verdict = "Bit-Identical"
        summary = (
            f"Files null completely (RMS {diff_rms_db:.1f} dB, Peak {diff_peak_db:.1f} dB) — "
            "identical audio streams."
        )
    elif corr >= 0.995 and diff_rms_db <= -24.0:
        verdict = "Lossy / Subtle Difference"
        summary = (
            f"Same source with small residual difference (RMS {diff_rms_db:.1f} dB, "
            f"Peak {diff_peak_db:.1f} dB, corr {corr:.4f}) — typical of Lossless vs MP3/AAC."
        )
    elif corr >= 0.90:
        verdict = "Same Master (Level / EQ Shift)"
        summary = (
            f"Strongly correlated ({corr:.3f}) but noticeable difference (RMS {diff_rms_db:.1f} dB) — "
            "likely volume, ReplayGain, or subtle EQ/remaster difference."
        )
    else:
        verdict = "Different Master / Recording"
        summary = (
            f"Low correlation ({corr:.3f}, RMS diff {diff_rms_db:.1f} dB) — "
            "different mastering, tempo, or recording."
        )

    # Render quick difference spectrogram PNG via ffmpeg (optional visual)
    diff_png = b""
    if not bit_identical:
        try:
            # Pipe the exact aligned difference stereo float32 buffer straight into ffmpeg showspectrumpic
            diff_buf = array.array("f", (a[ia0 + i] - b[ib0 + i] for i in range(eval_frames * 2)))
            if sys.byteorder != "little":
                diff_buf.byteswap()
            p_spec = subprocess.run(
                [
                    ffmpeg_bin,
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "f32le",
                    "-ar",
                    str(sr),
                    "-ac",
                    "2",
                    "-i",
                    "-",
                    "-lavfi",
                    "showspectrumpic=s=960x300:mode=combined:color=magma:scale=log:fscale=lin:legend=0:drange=105",
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ],
                input=diff_buf.tobytes(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                creationflags=SUBPROCESS_FLAGS,
            )
            if p_spec.returncode == 0 and p_spec.stdout.startswith(b"\x89PNG"):
                diff_png = p_spec.stdout
        except Exception:
            diff_png = b""

    return NullTestResult(
        path_a=path_a,
        path_b=path_b,
        verdict=verdict,
        offset_samples=best_fine_lag,
        offset_ms=offset_ms,
        sample_rate=sr,
        diff_rms_db=diff_rms_db,
        diff_peak_db=diff_peak_db,
        correlation=corr,
        bit_identical=bit_identical,
        summary=summary,
        diff_spec_png=diff_png,
        eval_duration_sec=round(eval_frames / max(1, sr), 2),
    )


class NullTestWorker(QThread):
    """Background worker for sample-aligned A - B Null Test."""

    finished_null = pyqtSignal(object)  # NullTestResult

    def __init__(self, path_a: str, path_b: str, sample_rate: int = 44100, parent=None):
        super().__init__(parent)
        self._path_a = path_a
        self._path_b = path_b
        self._sr = sample_rate if 8000 <= sample_rate <= 96000 else 44100

    def run(self) -> None:
        res = run_null_test(self._path_a, self._path_b, sr=self._sr)
        self.finished_null.emit(res)
