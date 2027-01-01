import hashlib
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.scanner import Track

_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s+")
_BRACKET_GROUP_RE = re.compile(r"\s*(?:\([^()]*\)|\[[^\[\]]*\]|（[^（）]*）|【[^【】]*】)")
_DASH_EDITION_RE = re.compile(
    r"\s+[-–—]\s+(?:(?:\d{4}\s+)?remaster(?:ed)?(?:\s+\d{4})?|bonus\s+track|deluxe(?:\s+edition)?)\s*$",
    re.IGNORECASE,
)
_REMASTER_ONLY_RE = re.compile(r"\bremaster(?:ed)?\b", re.IGNORECASE)
_DISTINCT_VERSION_RE = re.compile(
    r"\b(?:live|acoustic|unplugged|remix|mix|edit|radio|extended|club|dub|vip|"
    r"instrumental|inst|karaoke|off\s*vocal|acapella|a\s*cappella|demo|rehearsal|"
    r"piano|orchestral|symphonic|strings|solo|cover|tribute|reprise|outro|interlude|"
    r"medley|mashup|sped\s*up|slowed|reverb|8d|nightcore|tv\s*size|short|full\s*ver|"
    r"part\s*\d+|pt\.?\s*\d+|vol\.?\s*\d+|take\s*\d+|act\s*[ivx\d]+|phase\s*\d+|"
    r"movement\s*[ivx\d]+|mov\.?\s*[ivx\d]+|scene\s*\d+|"
    r"ver\.?|version|arranged|arrangement|arr\.?|alternate|alt\.?|"
    r"explicit|clean|censored|uncensored|mono|stereo|surround|5\.1|atmos)\b",
    re.IGNORECASE,
)
_FEAT_TAIL_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\b.*$", re.IGNORECASE)
_LEADING_THE_RE = re.compile(r"^the\s+(?=\S)", re.IGNORECASE)
_QUICK_HASH_CHUNK = 64 * 1024  # 64 KB head + 64 KB tail
_FULL_HASH_CHUNK = 256 * 1024


@dataclass
class DuplicateGroup:
    label: str
    tracks: list[Track]  # Sorted best-quality first
    best_abs_path: str
    recoverable_bytes: int
    best_reason: str = ""


def _strip_accents(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _norm_text(text: str) -> str:
    if not text:
        return ""
    cleaned = _NON_ALNUM_RE.sub(" ", _strip_accents(text).casefold())
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def _norm_title(title: str) -> str:
    """Normalize a track/album title, stripping non-version parenthetical subtitles & remaster tags.

    Preserves genuinely distinct versions (Live, Acoustic, Remix, Instrumental, Demo, etc.).
    """
    if not title:
        return ""
    base = title.strip()

    def _keep_or_strip(match: re.Match) -> str:
        seg = match.group(0)
        norm_seg = _strip_accents(seg)
        if _REMASTER_ONLY_RE.search(norm_seg):
            # Strip pure remaster tags like "(2016 Remaster)" or "(Remastered Version)"
            # unless the bracket also marks a distinct recording (e.g. Live/Mono/Mix).
            without_ver = re.sub(r"\b(?:ver\.?|version)\b", "", norm_seg, flags=re.IGNORECASE)
            if not _DISTINCT_VERSION_RE.search(without_ver):
                return " "
        if _DISTINCT_VERSION_RE.search(norm_seg):
            return seg
        return " "

    stripped = _BRACKET_GROUP_RE.sub(_keep_or_strip, base)
    stripped = _DASH_EDITION_RE.sub("", stripped)
    norm = _norm_text(stripped)
    return norm if norm else _norm_text(base)


def _norm_artist(artist: str) -> str:
    """Normalize an artist name (accents, leading 'The ', and 'feat.' tail)."""
    if not artist:
        return ""
    s = _strip_accents(artist).strip()
    s = _FEAT_TAIL_RE.sub("", s).strip()
    s = _LEADING_THE_RE.sub("", s).strip()
    norm = _norm_text(s)
    return norm if norm else _norm_text(artist)


def track_quality_key(track: Track) -> tuple:
    """Sort key (higher is better) for choosing the best copy in a duplicate group."""
    is_real = 0 if Path(track.abs_path).is_symlink() else 1
    if track.is_lossless:
        q_metrics = (
            1 if track.is_hires else 0,
            1,
            track.sample_rate or 0,
            track.bit_depth or 0,
            track.bitrate or 0,
        )
    else:
        q_metrics = (
            0,
            0,
            track.bitrate or 0,
            track.sample_rate or 0,
            track.bit_depth or 0,
        )
    return (
        is_real,
        *q_metrics,
        track.size or 0,
        1 if track.has_cover else 0,
        -len(track.abs_path),
        track.abs_path.casefold(),
    )


def _fmt_khz(sr: int) -> str:
    if sr <= 0:
        return "0 kHz"
    khz = sr / 1000.0
    return f"{int(khz)} kHz" if khz == int(khz) else f"{khz:.1f} kHz"


def explain_best_reason(best: Track, runner_up: Track) -> str:
    """Return a concise human-readable reason why `best` outranks `runner_up`."""
    best_real = 0 if Path(best.abs_path).is_symlink() else 1
    up_real = 0 if Path(runner_up.abs_path).is_symlink() else 1
    if best_real != up_real:
        return "Real file over symlink"

    if best.is_lossless and not runner_up.is_lossless:
        return "Hi-Res lossless over lossy" if best.is_hires else "Lossless over lossy"

    if best.is_lossless and runner_up.is_lossless:
        if best.is_hires and not runner_up.is_hires:
            return "Hi-Res lossless"
        if (best.sample_rate or 0) > (runner_up.sample_rate or 0):
            return f"Higher sample rate ({_fmt_khz(best.sample_rate)} vs {_fmt_khz(runner_up.sample_rate)})"
        if (best.bit_depth or 0) > (runner_up.bit_depth or 0):
            return f"Higher bit depth ({best.bit_depth}-bit vs {runner_up.bit_depth}-bit)"
        if (best.bitrate or 0) > (runner_up.bitrate or 0):
            return f"Higher bitrate ({best.bitrate} vs {runner_up.bitrate} kbps)"
    else:
        if (best.bitrate or 0) > (runner_up.bitrate or 0):
            return f"Higher bitrate ({best.bitrate} vs {runner_up.bitrate} kbps)"
        if (best.sample_rate or 0) > (runner_up.sample_rate or 0):
            return f"Higher sample rate ({_fmt_khz(best.sample_rate)} vs {_fmt_khz(runner_up.sample_rate)})"
        if (best.bit_depth or 0) > (runner_up.bit_depth or 0):
            return f"Higher bit depth ({best.bit_depth}-bit vs {runner_up.bit_depth}-bit)"

    if (best.size or 0) > (runner_up.size or 0):
        return "Larger file size"
    if best.has_cover and not runner_up.has_cover:
        return "Has cover art"
    if len(best.abs_path) < len(runner_up.abs_path):
        return "Shorter path (tie)"
    return "Equal quality (tie)"


def _make_group(label: str, items: list[Track]) -> DuplicateGroup:
    ordered = sorted(items, key=track_quality_key, reverse=True)
    best = ordered[0]
    reason = explain_best_reason(best, ordered[1]) if len(ordered) >= 2 else ""
    recoverable = sum(max(0, t.size) for t in ordered[1:])
    return DuplicateGroup(
        label=label,
        tracks=ordered,
        best_abs_path=best.abs_path,
        recoverable_bytes=recoverable,
        best_reason=reason,
    )


def _cluster_by_duration(tracks: list[Track], tolerance_secs: int = 3) -> list[list[Track]]:
    """Split a bucket into clusters whose durations are within tolerance_secs."""
    if len(tracks) < 2:
        return []
    known = [t for t in tracks if t.duration > 0]
    unknown = [t for t in tracks if t.duration <= 0]

    clusters: list[list[Track]] = []
    if known:
        known.sort(key=lambda t: t.duration)
        cur: list[Track] = [known[0]]
        for trk in known[1:]:
            if trk.duration - cur[-1].duration <= tolerance_secs:
                cur.append(trk)
            else:
                if len(cur) >= 2:
                    clusters.append(cur)
                cur = [trk]
        if len(cur) >= 2:
            clusters.append(cur)

    if len(unknown) >= 2:
        clusters.append(unknown)
    return clusters


def _is_flac_track(track: Track) -> bool:
    return track.fmt.upper() == "FLAC" or Path(track.abs_path).suffix.lower() == ".flac"


def _read_flac_md5(path: Path) -> Optional[str]:
    """Read the embedded STREAMINFO audio MD5 from a FLAC header (instant, ignores tags/art)."""
    try:
        from mutagen.flac import FLAC

        audio = FLAC(path)
        sig = getattr(getattr(audio, "info", None), "md5_signature", 0) or 0
        if not isinstance(sig, int) or sig <= 0:
            return None
        return f"{sig:032x}"
    except Exception:
        return None


def _ffmpeg_audio_md5(
    path: Path,
    ffmpeg_bin: str,
    cancel_check: Callable[[], bool],
) -> Optional[str]:
    """Hash decoded audio stream via ffmpeg -f md5 (ignores all metadata/cover art)."""
    if cancel_check():
        return None
    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(path),
        "-vn",
        "-sn",
        "-dn",
        "-c:a",
        "pcm_s32le",
        "-f",
        "md5",
        "-",
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            creationflags=creationflags,
        )
        while proc.poll() is None:
            if cancel_check():
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return None
            try:
                out, _ = proc.communicate(timeout=0.15)
                break
            except subprocess.TimeoutExpired:
                continue
        else:
            out, _ = proc.communicate(timeout=2)

        if proc.returncode != 0 or not out:
            return None
        for line in out.splitlines():
            s = line.strip()
            if s.upper().startswith("MD5="):
                digest = s.split("=", 1)[1].strip().lower()
                if len(digest) == 32:
                    return digest
        return None
    except Exception:
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        return None


def _find_flac_md5_groups(
    tracks: list[Track],
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Callable[[], bool] = lambda: False,
    unset_md5_out: Optional[set[str]] = None,
) -> list[tuple[str, list[Track]]]:
    """Find FLAC tracks with identical embedded STREAMINFO audio MD5 (within ±1s duration)."""
    flac_tracks = [t for t in tracks if _is_flac_track(t)]
    if len(flac_tracks) < 2:
        return []
    clusters = _cluster_by_duration(flac_tracks, tolerance_secs=1)
    candidates = [t for cl in clusters for t in cl]
    if len(candidates) < 2:
        return []

    by_md5: dict[str, list[Track]] = {}
    total = len(candidates)
    for idx, trk in enumerate(candidates, start=1):
        if cancel_check():
            return []
        if progress_cb:
            progress_cb(idx, total, f"Checking FLAC audio MD5: {Path(trk.abs_path).name}...")
        digest = _read_flac_md5(Path(trk.abs_path))
        if digest:
            by_md5.setdefault(digest, []).append(trk)
        elif unset_md5_out is not None:
            unset_md5_out.add(trk.abs_path)

    return [(digest, items) for digest, items in by_md5.items() if len(items) >= 2]


def _quick_head_tail_hash(path: Path, size: int) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            head = fh.read(_QUICK_HASH_CHUNK)
            h.update(head)
            if size > _QUICK_HASH_CHUNK:
                tail_pos = max(_QUICK_HASH_CHUNK, size - _QUICK_HASH_CHUNK)
                fh.seek(tail_pos)
                h.update(fh.read(_QUICK_HASH_CHUNK))
        return h.hexdigest()
    except OSError:
        return None


def _full_sha256(path: Path, cancel_check: Callable[[], bool]) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                if cancel_check():
                    return None
                chunk = fh.read(_FULL_HASH_CHUNK)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _merge_track_clusters(clusters: list[list[Track]]) -> list[list[Track]]:
    """Merge overlapping Track lists via Union-Find keyed by abs_path."""
    parent: dict[str, str] = {}
    track_by_path: dict[str, Track] = {}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for cl in clusters:
        if len(cl) < 2:
            continue
        first_p = cl[0].abs_path
        for t in cl:
            p = t.abs_path
            if p not in parent:
                parent[p] = p
                track_by_path[p] = t
            union(first_p, p)

    grouped: dict[str, list[Track]] = {}
    for p, t in track_by_path.items():
        grouped.setdefault(find(p), []).append(t)
    return [items for items in grouped.values() if len(items) >= 2]


def find_duplicates(
    tracks: list[Track],
    mode: str = "smart",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Callable[[], bool] = lambda: False,
) -> list[DuplicateGroup]:
    """Find duplicate tracks using smart tags+FLAC MD5, tag+duration, exact audio stream, or SHA-256."""
    if len(tracks) < 2:
        return []

    # Deduplicate tracks referring to the exact same underlying file (symlinks / hardlinks),
    # always preferring a real non-symlink path so the real file is never trashed for a symlink.
    deduped_tracks: list[Track] = []
    seen_inodes: dict[tuple[int, int], int] = {}
    live_sizes: dict[str, int] = {}
    for t in tracks:
        p = Path(t.abs_path)
        try:
            st = p.stat()
            inode_key = (st.st_dev, st.st_ino) if st.st_ino else None
            live_sizes[t.abs_path] = int(st.st_size)
        except OSError:
            inode_key = None
            live_sizes[t.abs_path] = int(t.size)
        if inode_key is None:
            deduped_tracks.append(t)
        elif inode_key not in seen_inodes:
            seen_inodes[inode_key] = len(deduped_tracks)
            deduped_tracks.append(t)
        else:
            prev_idx = seen_inodes[inode_key]
            prev = deduped_tracks[prev_idx]
            if Path(prev.abs_path).is_symlink() and not p.is_symlink():
                deduped_tracks[prev_idx] = t
    tracks = deduped_tracks
    if len(tracks) < 2:
        return []

    groups: list[DuplicateGroup] = []

    if mode == "exact_sha256":
        # Stage 1: Group by exact byte size (live stat size; skip size <= 0 or unique sizes)
        by_size: dict[int, list[Track]] = {}
        for t in tracks:
            sz = live_sizes.get(t.abs_path, t.size)
            if sz > 0:
                by_size.setdefault(sz, []).append(t)
        size_candidates = [items for items in by_size.values() if len(items) >= 2]
        total_stage2 = sum(len(items) for items in size_candidates)
        if total_stage2 == 0:
            return []

        # Stage 2: Quick 64 KB head+tail fingerprint
        by_quick: dict[tuple[int, str], list[Track]] = {}
        done = 0
        for items in size_candidates:
            for trk in items:
                if cancel_check():
                    return []
                done += 1
                if progress_cb:
                    progress_cb(done, total_stage2, f"Fingerprinting {Path(trk.abs_path).name}...")
                sz = live_sizes.get(trk.abs_path, trk.size)
                qh = _quick_head_tail_hash(Path(trk.abs_path), sz)
                if qh:
                    by_quick.setdefault((sz, qh), []).append(trk)

        quick_candidates = [items for items in by_quick.values() if len(items) >= 2]
        total_stage3 = sum(len(items) for items in quick_candidates)
        if total_stage3 == 0:
            return []

        # Stage 3: Full SHA-256 verification
        by_full: dict[str, list[Track]] = {}
        done = 0
        for items in quick_candidates:
            for trk in items:
                if cancel_check():
                    return []
                done += 1
                if progress_cb:
                    progress_cb(done, total_stage3, f"Verifying SHA-256: {Path(trk.abs_path).name}...")
                fh = _full_sha256(Path(trk.abs_path), cancel_check)
                if fh:
                    by_full.setdefault(fh, []).append(trk)

        for digest, items in by_full.items():
            if len(items) >= 2:
                first = items[0]
                disp = (
                    f"{first.artist} — {first.title}"
                    if (first.artist and first.title)
                    else (first.title or Path(first.abs_path).name)
                )
                groups.append(_make_group(f"{disp}  [SHA-256 {digest[:8]}]", items))

    elif mode == "exact_audio":
        # Stage 1: Instant FLAC STREAMINFO MD5
        unset_flac_paths: set[str] = set()
        flac_groups = _find_flac_md5_groups(
            tracks,
            progress_cb=progress_cb,
            cancel_check=cancel_check,
            unset_md5_out=unset_flac_paths,
        )
        if cancel_check():
            return []

        raw_clusters: list[list[Track]] = [items for _dig, items in flac_groups]

        # Stage 2: Run ffmpeg audio MD5 ONLY on tracks that have a non-FLAC or unset-MD5 FLAC
        # neighbor within ±1s (prevents duration-chaining from decoding unrelated FLACs).
        from riffle.quality import _find_quality_binary

        ffmpeg_bin = _find_quality_binary("ffmpeg")
        if ffmpeg_bin:
            need_ffmpeg_seeds = [
                t for t in tracks if (not _is_flac_track(t)) or (t.abs_path in unset_flac_paths)
            ]
            if need_ffmpeg_seeds:
                seed_known_durs = [t.duration for t in need_ffmpeg_seeds if t.duration > 0]
                seed_has_unknown = any(t.duration <= 0 for t in need_ffmpeg_seeds)
                ffmpeg_candidates: list[Track] = []
                for t in tracks:
                    if t.duration > 0:
                        if any(abs(t.duration - sd) <= 1 for sd in seed_known_durs):
                            ffmpeg_candidates.append(t)
                    elif seed_has_unknown:
                        ffmpeg_candidates.append(t)

                # Only hash if at least 2 candidates share a ±1s window
                valid_ff_clusters = _cluster_by_duration(ffmpeg_candidates, tolerance_secs=1)
                ff_targets = [t for cl in valid_ff_clusters for t in cl]
                if len(ff_targets) >= 2:
                    by_pcm_md5: dict[str, list[Track]] = {}
                    total_ff = len(ff_targets)
                    for done, trk in enumerate(ff_targets, start=1):
                        if cancel_check():
                            return []
                        if progress_cb:
                            progress_cb(
                                done,
                                total_ff,
                                f"Hashing audio stream: {Path(trk.abs_path).name}...",
                            )
                        digest = _ffmpeg_audio_md5(Path(trk.abs_path), ffmpeg_bin, cancel_check)
                        if digest:
                            by_pcm_md5.setdefault(digest, []).append(trk)
                    for items in by_pcm_md5.values():
                        if len(items) >= 2:
                            raw_clusters.append(items)

        for items in _merge_track_clusters(raw_clusters):
            ordered = sorted(items, key=track_quality_key, reverse=True)
            best = ordered[0]
            disp = (
                f"{best.artist} — {best.title}"
                if (best.artist and best.title)
                else (best.title or Path(best.abs_path).name)
            )
            groups.append(_make_group(f"{disp}  [Exact Audio]", items))

    elif mode == "artist_album_title":
        buckets: dict[tuple[str, str, str], list[Track]] = {}
        for t in tracks:
            a = _norm_artist(t.artist)
            alb = _norm_title(t.album)
            ttl = _norm_title(t.title)
            if not ttl:
                continue
            buckets.setdefault((a, alb, ttl), []).append(t)
        for items in buckets.values():
            if len(items) >= 2:
                first = items[0]
                art_part = f"{first.artist} — " if first.artist else ""
                alb_part = f" ({first.album})" if first.album else ""
                groups.append(_make_group(f"{art_part}{first.title}{alb_part}", items))

    elif mode == "title_duration":
        buckets_t: dict[str, list[Track]] = {}
        for t in tracks:
            ttl = _norm_title(t.title)
            if not ttl:
                continue
            buckets_t.setdefault(ttl, []).append(t)
        for items in buckets_t.values():
            for cluster in _cluster_by_duration(items, tolerance_secs=3):
                first = cluster[0]
                groups.append(_make_group(first.title or Path(first.abs_path).name, cluster))

    elif mode == "artist_title":
        # Smart Artist + Title within ±3s (tag-only)
        buckets_at: dict[tuple[str, str], list[Track]] = {}
        for t in tracks:
            a = _norm_artist(t.artist)
            ttl = _norm_title(t.title)
            if not ttl or not a:
                continue
            buckets_at.setdefault((a, ttl), []).append(t)
        for items in buckets_at.values():
            for cluster in _cluster_by_duration(items, tolerance_secs=3):
                first = cluster[0]
                groups.append(_make_group(f"{first.artist} — {first.title}", cluster))

    else:
        # Default: "smart" (Smart Artist + Title ±3s + Instant FLAC Audio MD5)
        raw_clusters = []

        # 1. Smart Artist + Title (±3s)
        buckets_smart: dict[tuple[str, str], list[Track]] = {}
        for t in tracks:
            a = _norm_artist(t.artist)
            ttl = _norm_title(t.title)
            if not ttl or not a:
                continue
            buckets_smart.setdefault((a, ttl), []).append(t)
        for items in buckets_smart.values():
            for cluster in _cluster_by_duration(items, tolerance_secs=3):
                raw_clusters.append(cluster)

        # 2. Instant FLAC STREAMINFO MD5 (catches identical FLAC audio regardless of tags)
        flac_md5_groups = _find_flac_md5_groups(
            tracks, progress_cb=progress_cb, cancel_check=cancel_check
        )
        if cancel_check():
            return []
        exact_audio_paths: set[str] = set()
        for _dig, items in flac_md5_groups:
            raw_clusters.append(items)
            for t in items:
                exact_audio_paths.add(t.abs_path)

        for items in _merge_track_clusters(raw_clusters):
            ordered = sorted(items, key=track_quality_key, reverse=True)
            best = ordered[0]
            disp = (
                f"{best.artist} — {best.title}"
                if (best.artist and best.title)
                else (best.title or Path(best.abs_path).name)
            )
            has_exact_audio = sum(1 for t in items if t.abs_path in exact_audio_paths) >= 2
            label = f"{disp}  [Exact Audio]" if has_exact_audio else disp
            groups.append(_make_group(label, items))

    # Sort groups by largest recoverable space first, then alphabetically
    groups.sort(key=lambda g: (-g.recoverable_bytes, g.label.casefold()))
    return groups


class DuplicateScanWorker(QThread):
    """Background worker for finding duplicates without blocking the UI."""

    progress = pyqtSignal(int, int, str)  # current, total, label
    finished_scan = pyqtSignal(list)      # list[DuplicateGroup]
    error = pyqtSignal(str)

    def __init__(self, tracks: list[Track], mode: str = "smart"):
        super().__init__()
        self.tracks = list(tracks)
        self.mode = mode
        self._cancelled = False
        self.was_cancelled = False

    def cancel(self):
        self._cancelled = True
        self.was_cancelled = True

    def run(self):
        try:
            groups = find_duplicates(
                self.tracks,
                mode=self.mode,
                progress_cb=lambda cur, tot, msg: self.progress.emit(cur, tot, msg),
                cancel_check=lambda: self._cancelled,
            )
            self.finished_scan.emit(groups)
        except Exception as exc:
            self.error.emit(str(exc))
