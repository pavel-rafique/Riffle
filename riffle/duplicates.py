import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QThread, pyqtSignal

from riffle.scanner import Track

_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s+")
_QUICK_HASH_CHUNK = 64 * 1024  # 64 KB head + 64 KB tail
_FULL_HASH_CHUNK = 256 * 1024


@dataclass
class DuplicateGroup:
    label: str
    tracks: list[Track]  # Sorted best-quality first
    best_abs_path: str
    recoverable_bytes: int


def _norm_text(text: str) -> str:
    if not text:
        return ""
    cleaned = _NON_ALNUM_RE.sub(" ", text.casefold())
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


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


def _make_group(label: str, items: list[Track]) -> DuplicateGroup:
    ordered = sorted(items, key=track_quality_key, reverse=True)
    best = ordered[0]
    recoverable = sum(max(0, t.size) for t in ordered[1:])
    return DuplicateGroup(
        label=label,
        tracks=ordered,
        best_abs_path=best.abs_path,
        recoverable_bytes=recoverable,
    )


def _cluster_by_duration(tracks: list[Track], tolerance_secs: int = 3) -> list[list[Track]]:
    """Split a tag-matched bucket into clusters whose durations are within tolerance_secs."""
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


def find_duplicates(
    tracks: list[Track],
    mode: str = "artist_title",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Callable[[], bool] = lambda: False,
) -> list[DuplicateGroup]:
    """Find duplicate tracks using tag+duration matching or 3-stage exact SHA-256."""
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

    elif mode == "artist_album_title":
        buckets: dict[tuple[str, str, str], list[Track]] = {}
        for t in tracks:
            a = _norm_text(t.artist)
            alb = _norm_text(t.album)
            ttl = _norm_text(t.title)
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
            ttl = _norm_text(t.title)
            if not ttl:
                continue
            buckets_t.setdefault(ttl, []).append(t)
        for items in buckets_t.values():
            for cluster in _cluster_by_duration(items, tolerance_secs=3):
                first = cluster[0]
                groups.append(_make_group(first.title or Path(first.abs_path).name, cluster))

    else:
        # Default: "artist_title" (Same Artist + Title within ±3s)
        buckets_at: dict[tuple[str, str], list[Track]] = {}
        for t in tracks:
            a = _norm_text(t.artist)
            ttl = _norm_text(t.title)
            if not ttl or not a:
                continue
            buckets_at.setdefault((a, ttl), []).append(t)
        for items in buckets_at.values():
            for cluster in _cluster_by_duration(items, tolerance_secs=3):
                first = cluster[0]
                groups.append(_make_group(f"{first.artist} — {first.title}", cluster))

    # Sort groups by largest recoverable space first, then alphabetically
    groups.sort(key=lambda g: (-g.recoverable_bytes, g.label.casefold()))
    return groups


class DuplicateScanWorker(QThread):
    """Background worker for finding duplicates without blocking the UI."""

    progress = pyqtSignal(int, int, str)  # current, total, label
    finished_scan = pyqtSignal(list)      # list[DuplicateGroup]
    error = pyqtSignal(str)

    def __init__(self, tracks: list[Track], mode: str = "artist_title"):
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
