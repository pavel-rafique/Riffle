import math
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.scanner import Track

RG_DEFAULT_TARGET_LUFS = -18.0  # ReplayGain 2.0 / foobar2000 standard (89 dB SPL)


@dataclass
class ReplayGainResult:
    abs_path: str
    title: str
    group_label: str
    status: str  # "OK", "Skipped", or error message
    track_gain: str = ""
    track_peak: str = ""
    album_gain: str = ""
    album_peak: str = ""
    is_album_mode: bool = False


def track_has_replaygain(track: Track) -> bool:
    return bool(
        track.rg_track_gain
        or track.rg_track_peak
        or track.rg_album_gain
        or track.rg_album_peak
    )


def _find_bundled_rg_binary(name: str) -> Optional[str]:
    """Look for a bundled rsgain/ffmpeg binary inside Riffle's folder or PyInstaller bundle."""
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
    return None


def detect_rg_engine() -> str:
    """Return the preferred available ReplayGain scan engine ('rsgain', 'ffmpeg', or '')."""
    if _find_bundled_rg_binary("rsgain") or shutil.which("rsgain"):
        return "rsgain"
    if _find_bundled_rg_binary("ffmpeg") or shutil.which("ffmpeg"):
        return "ffmpeg"
    return ""


def group_tracks_for_scan(
    tracks: list[Track], mode: str
) -> list[tuple[str, list[Track]]]:
    """Group tracks according to the chosen foobar2000-compatible scan mode."""
    if not tracks:
        return []
    if mode == "track":
        return [(t.title or Path(t.abs_path).name, [t]) for t in tracks]
    if mode == "single_album":
        albums = {t.album.strip() for t in tracks if t.album.strip()}
        label = next(iter(albums)) if len(albums) == 1 else f"Selection ({len(tracks)} tracks)"
        return [(label, list(tracks))]
    if mode == "albums_by_folders":
        groups: dict[str, list[Track]] = {}
        for t in tracks:
            folder = str(Path(t.abs_path).parent)
            groups.setdefault(folder, []).append(t)
        return [(Path(folder).name or folder, items) for folder, items in groups.items()]
    # Default: "albums_by_tags"
    groups_by_tag: dict[tuple[str, str], list[Track]] = {}
    labels: dict[tuple[str, str], str] = {}
    for t in tracks:
        artist_key = (t.album_artist or t.artist).strip().lower()
        album_key = t.album.strip().lower()
        key = (artist_key, album_key)
        groups_by_tag.setdefault(key, []).append(t)
        if key not in labels:
            alb_disp = t.album.strip() or "(No Album)"
            art_disp = (t.album_artist or t.artist).strip()
            labels[key] = f"{art_disp} — {alb_disp}" if art_disp else alb_disp
    return [(labels[k], items) for k, items in groups_by_tag.items()]


def _fmt_gain(val: float) -> str:
    return f"{val:+.2f} dB"


def _fmt_peak(val: float) -> str:
    return f"{max(0.0, val):.6f}"


def parse_rsgain_tsv(
    tsv_text: str,
    tracks: list[Track],
    group_label: str,
    album_mode: bool,
) -> list[ReplayGainResult]:
    """Parse `rsgain custom -s s -O [-a]` tab-delimited stdout into ReplayGainResults."""
    lines = [ln for ln in tsv_text.splitlines() if ln.strip()]
    data_rows: list[list[str]] = []
    for ln in lines:
        cols = ln.split("\t")
        if not cols:
            continue
        first = cols[0].strip()
        if first.lower() == "filename" or first.lower().startswith("sep="):
            continue
        data_rows.append(cols)

    album_gain_str = ""
    album_peak_str = ""
    track_rows: list[list[str]] = []
    for cols in data_rows:
        if album_mode and cols[0].strip().lower() == "album":
            try:
                val_ag = float(cols[2].strip())
                if math.isfinite(val_ag):
                    album_gain_str = _fmt_gain(val_ag)
            except (IndexError, ValueError):
                pass
            try:
                val_ap = float(cols[3].strip())
                if math.isfinite(val_ap):
                    album_peak_str = _fmt_peak(val_ap)
            except (IndexError, ValueError):
                pass
        else:
            track_rows.append(cols)

    # Match rows back to tracks by order (and full-path / basename fallback if a file failed)
    by_full: dict[str, list[tuple[int, list[str]]]] = {}
    by_name: dict[str, list[tuple[int, list[str]]]] = {}
    for r_idx, cols in enumerate(track_rows):
        raw_key = cols[0].strip()
        by_full.setdefault(raw_key, []).append((r_idx, cols))
        by_name.setdefault(Path(raw_key).name, []).append((r_idx, cols))

    used_rows: set[int] = set()

    def _pop_unused(bucket: Optional[list[tuple[int, list[str]]]]) -> Optional[list[str]]:
        if not bucket:
            return None
        while bucket:
            r_idx, r_cols = bucket.pop(0)
            if r_idx not in used_rows:
                used_rows.add(r_idx)
                return r_cols
        return None

    results: list[ReplayGainResult] = []
    use_positional = len(track_rows) == len(tracks)
    for idx, trk in enumerate(tracks):
        cols = None
        if use_positional:
            cols = track_rows[idx]
        else:
            res_p = str(Path(trk.abs_path).resolve())
            cols = _pop_unused(by_full.get(res_p)) or _pop_unused(by_full.get(trk.abs_path))
            if cols is None:
                fname = Path(trk.abs_path).name
                cols = _pop_unused(by_name.get(fname))

        if cols is None or len(cols) < 4:
            results.append(
                ReplayGainResult(
                    abs_path=trk.abs_path,
                    title=trk.title or Path(trk.abs_path).name,
                    group_label=group_label,
                    status="Error: scan failed",
                    is_album_mode=album_mode,
                )
            )
            continue

        try:
            tg_val = float(cols[2].strip())
            tp_val = float(cols[3].strip())
            if not (math.isfinite(tg_val) and math.isfinite(tp_val)):
                raise ValueError("non-finite ReplayGain output")
            tg = _fmt_gain(tg_val)
            tp = _fmt_peak(tp_val)
        except ValueError:
            results.append(
                ReplayGainResult(
                    abs_path=trk.abs_path,
                    title=trk.title or Path(trk.abs_path).name,
                    group_label=group_label,
                    status="Error: invalid scan output",
                    is_album_mode=album_mode,
                )
            )
            continue

        results.append(
            ReplayGainResult(
                abs_path=trk.abs_path,
                title=trk.title or Path(trk.abs_path).name,
                group_label=group_label,
                status="OK",
                track_gain=tg,
                track_peak=tp,
                album_gain=album_gain_str if album_mode else "",
                album_peak=album_peak_str if album_mode else "",
                is_album_mode=album_mode,
            )
        )
    return results


_FFMPEG_I_RE = re.compile(r"^\s*I:\s*([+-]?\d+(?:\.\d+)?)\s*LUFS", re.MULTILINE)
_FFMPEG_PEAK_RE = re.compile(r"^\s*Peak:\s*([+-]?\d+(?:\.\d+)?)\s*dBFS", re.MULTILINE)


def parse_ffmpeg_ebur128(stderr_text: str) -> tuple[Optional[float], Optional[float]]:
    """Extract (integrated_lufs, linear_peak) from ffmpeg ebur128 filter stderr output."""
    i_matches = _FFMPEG_I_RE.findall(stderr_text)
    p_matches = _FFMPEG_PEAK_RE.findall(stderr_text)
    lufs = float(i_matches[-1]) if i_matches else None
    peak: Optional[float] = None
    if p_matches:
        dbfs = float(p_matches[-1])
        peak = 10.0 ** (dbfs / 20.0)
    return lufs, peak


def _run_subprocess_cancellable(
    cmd: list[str],
    cancel_check: Callable[[], bool],
    register_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
    timeout_sec: float = 600.0,
) -> tuple[int, str, str]:
    import time

    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    if register_proc is not None:
        register_proc(proc)
    deadline = time.monotonic() + float(timeout_sec)
    try:
        while proc.poll() is None:
            if cancel_check():
                try:
                    proc.terminate()
                    proc.communicate(timeout=2)
                except Exception:
                    try:
                        proc.kill()
                        proc.communicate(timeout=2)
                    except Exception:
                        pass
                return -1, "", "Cancelled"
            if time.monotonic() >= deadline:
                try:
                    proc.kill()
                    proc.communicate(timeout=2)
                except Exception:
                    pass
                return -1, "", "Timed out"
            try:
                stdout, stderr = proc.communicate(timeout=0.15)
                return proc.returncode, stdout, stderr
            except subprocess.TimeoutExpired:
                continue
        stdout, stderr = proc.communicate()
        return proc.returncode, stdout, stderr
    finally:
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass
        if register_proc is not None:
            register_proc(None)


def scan_group_rsgain(
    tracks: list[Track],
    group_label: str,
    album_mode: bool,
    target_lufs: float = RG_DEFAULT_TARGET_LUFS,
    true_peak: bool = False,
    cancel_check: Callable[[], bool] = lambda: False,
    register_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
) -> list[ReplayGainResult]:
    lufs_int = int(round(target_lufs))
    rsgain_bin = _find_bundled_rg_binary("rsgain") or "rsgain"
    cmd = [rsgain_bin, "custom", "-s", "s", "-O", f"--loudness={lufs_int}"]
    if album_mode:
        cmd.append("-a")
    if true_peak:
        cmd.append("-t")
    cmd.extend(str(Path(t.abs_path).resolve()) for t in tracks)

    # Guard against Windows 32,767-char CreateProcessW command-line limit
    if sys.platform == "win32" and sum(len(a) + 3 for a in cmd) > 28000:
        if not album_mode and len(tracks) > 1:
            mid = len(tracks) // 2
            left = scan_group_rsgain(
                tracks[:mid], group_label, album_mode, target_lufs, true_peak, cancel_check, register_proc
            )
            if cancel_check():
                return []
            right = scan_group_rsgain(
                tracks[mid:], group_label, album_mode, target_lufs, true_peak, cancel_check, register_proc
            )
            return left + right
        if _find_bundled_rg_binary("ffmpeg") or shutil.which("ffmpeg"):
            return scan_group_ffmpeg(
                tracks, group_label, album_mode, target_lufs, true_peak, cancel_check, register_proc
            )

    try:
        rc, stdout, stderr = _run_subprocess_cancellable(cmd, cancel_check, register_proc)
    except OSError as exc:
        return [
            ReplayGainResult(
                abs_path=t.abs_path,
                title=t.title or Path(t.abs_path).name,
                group_label=group_label,
                status=f"Error: {exc}",
                is_album_mode=album_mode,
            )
            for t in tracks
        ]
    if cancel_check():
        return []
    if rc != 0 and not stdout.strip():
        err_msg = (stderr.strip().splitlines() or ["rsgain failed"])[-1]
        return [
            ReplayGainResult(
                abs_path=t.abs_path,
                title=t.title or Path(t.abs_path).name,
                group_label=group_label,
                status=f"Error: {err_msg}",
                is_album_mode=album_mode,
            )
            for t in tracks
        ]
    return parse_rsgain_tsv(stdout, tracks, group_label, album_mode)


def scan_group_ffmpeg(
    tracks: list[Track],
    group_label: str,
    album_mode: bool,
    target_lufs: float = RG_DEFAULT_TARGET_LUFS,
    true_peak: bool = False,
    cancel_check: Callable[[], bool] = lambda: False,
    register_proc: Optional[Callable[[Optional[subprocess.Popen]], None]] = None,
) -> list[ReplayGainResult]:
    peak_mode = "true" if true_peak else "sample"
    per_track: list[tuple[Track, Optional[float], Optional[float], str]] = []
    valid_lufs: list[float] = []
    valid_peaks: list[float] = []

    for trk in tracks:
        if cancel_check():
            return []
        ffmpeg_bin = _find_bundled_rg_binary("ffmpeg") or "ffmpeg"
        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-i",
            str(Path(trk.abs_path).resolve()),
            "-filter:a",
            f"ebur128=peak={peak_mode}",
            "-f",
            "null",
            "-",
        ]
        try:
            rc, _stdout, stderr = _run_subprocess_cancellable(cmd, cancel_check, register_proc)
        except OSError as exc:
            per_track.append((trk, None, None, f"Error: {exc}"))
            continue
        if cancel_check():
            return []
        lufs, peak = parse_ffmpeg_ebur128(stderr)
        if rc != 0 or lufs is None:
            per_track.append((trk, None, None, "Error: ffmpeg scan failed"))
        else:
            per_track.append((trk, lufs, peak, "OK"))
            valid_lufs.append(lufs)
            if peak is not None:
                valid_peaks.append(peak)

    album_gain_str = ""
    album_peak_str = ""
    if album_mode and valid_lufs:
        mean_energy = sum(10.0 ** (v / 10.0) for v in valid_lufs) / len(valid_lufs)
        if mean_energy > 0:
            album_lufs = 10.0 * math.log10(mean_energy)
            album_gain_str = _fmt_gain(target_lufs - album_lufs)
        if valid_peaks:
            album_peak_str = _fmt_peak(max(valid_peaks))

    results: list[ReplayGainResult] = []
    for trk, lufs, peak, status in per_track:
        if status != "OK" or lufs is None:
            results.append(
                ReplayGainResult(
                    abs_path=trk.abs_path,
                    title=trk.title or Path(trk.abs_path).name,
                    group_label=group_label,
                    status=status,
                    is_album_mode=album_mode,
                )
            )
            continue
        results.append(
            ReplayGainResult(
                abs_path=trk.abs_path,
                title=trk.title or Path(trk.abs_path).name,
                group_label=group_label,
                status="OK",
                track_gain=_fmt_gain(target_lufs - lufs),
                track_peak=_fmt_peak(peak) if peak is not None else "",
                album_gain=album_gain_str if album_mode else "",
                album_peak=album_peak_str if album_mode else "",
                is_album_mode=album_mode,
            )
        )
    return results


class ReplayGainScanWorker(QThread):
    """Background worker that scans tracks for ReplayGain & Peak without modifying files."""

    progress = pyqtSignal(int, int, str)  # done, total, label
    group_scanned = pyqtSignal(list)      # list[ReplayGainResult]
    finished_scan = pyqtSignal(list)      # list[ReplayGainResult]
    error = pyqtSignal(str)

    def __init__(
        self,
        tracks: list[Track],
        mode: str = "albums_by_tags",
        target_lufs: float = RG_DEFAULT_TARGET_LUFS,
        true_peak: bool = False,
        skip_existing: bool = False,
        engine: Optional[str] = None,
    ):
        super().__init__()
        self.tracks = list(tracks)
        self.mode = mode
        self.target_lufs = float(target_lufs)
        self.true_peak = bool(true_peak)
        self.skip_existing = bool(skip_existing)
        self.engine = engine or detect_rg_engine()
        self._cancelled = False
        self.was_cancelled = False
        self._active_proc: Optional[subprocess.Popen] = None

    def cancel(self):
        self._cancelled = True
        self.was_cancelled = True
        proc = self._active_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _set_proc(self, proc: Optional[subprocess.Popen]):
        self._active_proc = proc

    def run(self):
        if not self.engine:
            self.error.emit(
                "No ReplayGain scanner found. Please install 'rsgain' or 'ffmpeg'."
            )
            return

        groups = group_tracks_for_scan(self.tracks, self.mode)
        album_mode = self.mode != "track"
        total = len(self.tracks)
        done = 0
        all_results: list[ReplayGainResult] = []
        readonly_exts = {".aac", ".dff"}

        try:
            for group_label, group_tracks in groups:
                if self._cancelled:
                    break

                writable_tracks = [
                    t for t in group_tracks if Path(t.abs_path).suffix.lower() not in readonly_exts
                ]
                ro_tracks = [
                    t for t in group_tracks if Path(t.abs_path).suffix.lower() in readonly_exts
                ]
                if ro_tracks:
                    ro_res = [
                        ReplayGainResult(
                            abs_path=t.abs_path,
                            title=t.title or Path(t.abs_path).name,
                            group_label=group_label,
                            status="Skipped (read-only format)",
                            is_album_mode=album_mode,
                        )
                        for t in ro_tracks
                    ]
                    done += len(ro_tracks)
                    all_results.extend(ro_res)
                    self.group_scanned.emit(ro_res)
                    self.progress.emit(done, total, group_label)
                if not writable_tracks:
                    continue

                already_done = (
                    all(bool(t.rg_track_gain and t.rg_album_gain) for t in writable_tracks)
                    if album_mode
                    else all(bool(t.rg_track_gain) for t in writable_tracks)
                )
                if self.skip_existing and already_done:
                    skipped = [
                        ReplayGainResult(
                            abs_path=t.abs_path,
                            title=t.title or Path(t.abs_path).name,
                            group_label=group_label,
                            status="Skipped (already tagged)",
                            track_gain=t.rg_track_gain,
                            track_peak=t.rg_track_peak,
                            album_gain=t.rg_album_gain,
                            album_peak=t.rg_album_peak,
                            is_album_mode=album_mode,
                        )
                        for t in writable_tracks
                    ]
                    done += len(writable_tracks)
                    all_results.extend(skipped)
                    self.group_scanned.emit(skipped)
                    self.progress.emit(done, total, group_label)
                    continue

                self.progress.emit(done, total, f"Scanning: {group_label}")
                if self.engine == "rsgain":
                    batch = scan_group_rsgain(
                        writable_tracks,
                        group_label=group_label,
                        album_mode=album_mode,
                        target_lufs=self.target_lufs,
                        true_peak=self.true_peak,
                        cancel_check=lambda: self._cancelled,
                        register_proc=self._set_proc,
                    )
                else:
                    batch = scan_group_ffmpeg(
                        writable_tracks,
                        group_label=group_label,
                        album_mode=album_mode,
                        target_lufs=self.target_lufs,
                        true_peak=self.true_peak,
                        cancel_check=lambda: self._cancelled,
                        register_proc=self._set_proc,
                    )

                if self._cancelled:
                    break
                done += len(writable_tracks)
                all_results.extend(batch)
                self.group_scanned.emit(batch)
                self.progress.emit(done, total, group_label)

            self.finished_scan.emit(all_results)
        except Exception as exc:
            self.error.emit(str(exc))
