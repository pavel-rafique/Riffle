"""Table model, filter criteria, and sort/filter proxy model for the main library."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication

from riffle.file_ops import is_inside_folder
from riffle.organizer import _resolve_base_dir, get_track_tag, is_track_path_out_of_sync
from riffle.replaygain import track_has_replaygain
from riffle.scanner import Track
from riffle.ui.common import (
    UNTAGGED_FILTER,
    format_bit_depth,
    format_duration,
    format_sample_spec,
    format_size,
    format_timestamp,
)
from riffle.ui.search import (
    SearchTerm,
    _track_matches_term,
    build_track_search_haystack,
    normalize_search_str,
    parse_smart_search,
)

def _split_tag_tokens(raw_tag: str) -> list[str]:
    if not raw_tag:
        return []
    return [part.strip() for part in raw_tag.split(";") if part.strip()]


_SUSPECTED_MULTI_ARTIST_RE = re.compile(
    r"\S\s*,\s*\S"
    r"|\b(?:featuring|feat|ft)(?:\.|\b)"
    r"|\s+(?:&|and|\+|x|×|vs\.?|with|/)\s+",
    re.IGNORECASE,
)

_SUSPECTED_MULTI_ALBUM_ARTIST_RE = re.compile(
    r"\b(?:featuring|feat|ft)(?:\.|\b)"
    r"|\s+(?:and|\+|x|×|vs\.?|with|/)\s+",
    re.IGNORECASE,
)

_COMMA_SEP_RE = re.compile(r"\S\s*,\s*\S")
_ALBUM_ARTIST_AMP_RE = re.compile(r"\S\s+&\s+\S")


def has_multiple_artists(track: Track) -> bool:
    """True when Artist has 2+ ';' values, or Album Artist has 2+ ';' values or ' & '."""
    return (
        len(_split_tag_tokens(track.artist)) >= 2
        or len(_split_tag_tokens(track.album_artist)) >= 2
        or bool(_ALBUM_ARTIST_AMP_RE.search(track.album_artist or ""))
    )


def has_suspected_multiple_artists(track: Track) -> bool:
    """True when Artist or Album Artist contains unsplit collab separators.

    Note: ' & ' and 'A, B & C' list formatting are allowed as intentional in
    Album Artist (for joint-album DAP compatibility), while plain comma lists
    without '&' and all unsplit separators in Artist are still flagged.
    """
    for token in _split_tag_tokens(track.artist):
        if _SUSPECTED_MULTI_ARTIST_RE.search(token):
            return True
    for token in _split_tag_tokens(track.album_artist):
        if _SUSPECTED_MULTI_ALBUM_ARTIST_RE.search(token):
            return True
        if _COMMA_SEP_RE.search(token) and not _ALBUM_ARTIST_AMP_RE.search(token):
            return True
    return False


@dataclass
class FilterCriteria:
    general: str = ""
    artist: str = ""
    album: str = ""
    title: str = ""
    composer: str = ""
    comment: str = ""
    path_sub: str = ""
    genre: str = "ALL"
    language: str = "ALL"
    fmt: str = "ALL"
    year_from: Optional[int] = None
    year_to: Optional[int] = None
    audio_spec: str = "ALL"
    bitrate_min: Optional[int] = None
    bitrate_max: Optional[int] = None
    dur_min: Optional[int] = None
    dur_max: Optional[int] = None
    audit: str = "ALL"
    isolate_field: str = ""
    isolate_value: str = ""


class TrackTableModel(QAbstractTableModel):
    COLUMNS = [
        "#",
        "Title",
        "Artist",
        "Album",
        "Genre",
        "Language",
        "Year",
        "Format",
        "Bitrate",
        "Duration",
        "Size",
        "Composer",
        "Sample Rate",
        "Comment",
        "Album Artist",
        "Disc #",
        "Cover",
        "Absolute Path",
        "Track Gain",
        "Track Peak",
        "Album Gain",
        "Album Peak",
        "Bit Depth",
        "Date Added",
        "Date Modified",
    ]
    DEFAULT_HIDDEN_COLS = {11, 12, 13, 14, 15, 16, 18, 19, 20, 21, 23, 24}
    RIGHT_ALIGNED_COLS = {0, 6, 7, 8, 9, 10, 12, 15, 18, 19, 20, 21, 22, 23, 24}
    CENTER_ALIGNED_COLS = {16}
    COLUMN_TO_TAG_FIELD = {
        0: "track_num",
        1: "title",
        2: "artist",
        3: "album",
        4: "genre",
        5: "language",
        6: "date",
        11: "composer",
        13: "comment",
        14: "album_artist",
        15: "disc_num",
    }
    RG_COLUMN_TO_FIELD = {
        18: "rg_track_gain",
        19: "rg_track_peak",
        20: "rg_album_gain",
        21: "rg_album_peak",
    }
    BATCHABLE_TAG_FIELDS = {
        "artist",
        "album_artist",
        "album",
        "genre",
        "language",
        "date",
        "composer",
        "comment",
        "disc_num",
    }

    # source_row, column_label, tag_field, new_value
    tag_edit_requested = pyqtSignal(int, str, str, str)

    def __init__(self):
        super().__init__()
        self._tracks: list[Track] = []
        self._trashed_paths: set[str] = set()
        self._session_edits: dict[str, dict[str, str]] = {}  # abs_path -> {field: original_val}
        self._moved_orig_paths: dict[str, str] = {}  # current_abs -> original_abs_before_move

    @staticmethod
    def _field_value_for_track(track: Track, field_name: str) -> str:
        if field_name in ("date", "year"):
            return track.raw_date or (str(track.year) if track.year is not None else "")
        if field_name == "track_num":
            if track.track_num is None:
                return ""
            return f"{track.track_num}/{track.track_total}" if track.track_total else str(track.track_num)
        if field_name == "disc_num":
            if track.disc_num is None:
                return ""
            return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
        return str(getattr(track, field_name, "") or "")

    def record_session_tag_edits(
        self,
        before_by_path: dict[str, dict[str, str]],
        updated_pairs: list[tuple[str, Track]],
    ):
        for old_abs, new_trk in updated_pairs:
            prev_fields = before_by_path.get(old_abs)
            if not prev_fields:
                try:
                    prev_fields = before_by_path.get(str(Path(old_abs).resolve()))
                except OSError:
                    prev_fields = None
            if not prev_fields:
                continue
            entry = self._session_edits.setdefault(new_trk.abs_path, {})
            is_moved = new_trk.abs_path in self._moved_orig_paths
            for field_name, before_val in prev_fields.items():
                baseline = entry.setdefault(field_name, before_val)
                current_val = self._field_value_for_track(new_trk, field_name)
                if current_val == baseline:
                    if is_moved and before_val != current_val:
                        entry[field_name] = before_val
                    else:
                        entry.pop(field_name, None)
            if not entry:
                self._session_edits.pop(new_trk.abs_path, None)

    def clear_session_edits(self):
        self._moved_orig_paths.clear()
        if self._session_edits:
            self._session_edits.clear()
            if self._tracks:
                self.dataChanged.emit(
                    self.index(0, 0),
                    self.index(len(self._tracks) - 1, len(self.COLUMNS) - 1),
                )

    def is_session_edited(self, abs_path: str) -> bool:
        return bool(self._session_edits.get(abs_path))

    def row_for_path(self, abs_path: str) -> Optional[int]:
        for idx, trk in enumerate(self._tracks):
            if trk.abs_path == abs_path:
                return idx
        return None

    def session_edit_original(self, abs_path: str, field_name: str) -> Optional[str]:
        entry = self._session_edits.get(abs_path)
        if entry is None or field_name not in entry:
            return None
        return entry[field_name]

    def set_tracks(self, tracks: list[Track]):
        self.beginResetModel()
        self._tracks = tracks
        self._trashed_paths.clear()
        self.endResetModel()

    def append_tracks(self, new_tracks: list[Track]) -> tuple[int, int]:
        """Appends tracks not already in the table (deduplicated by abs_path)."""
        if not new_tracks:
            return 0, 0
        existing = {t.abs_path for t in self._tracks}
        to_add: list[Track] = []
        skipped = 0
        for trk in new_tracks:
            if trk.abs_path in existing:
                skipped += 1
                continue
            existing.add(trk.abs_path)
            to_add.append(trk)
        if to_add:
            start_row = len(self._tracks)
            self.beginInsertRows(QModelIndex(), start_row, start_row + len(to_add) - 1)
            self._tracks.extend(to_add)
            self.endInsertRows()
        return len(to_add), skipped

    def apply_updated_tracks(self, updated_pairs: list[tuple[str, Track]]):
        if not updated_pairs:
            return
        upd_map = {old_abs: new_trk for old_abs, new_trk in updated_pairs}
        min_row: Optional[int] = None
        max_row: Optional[int] = None
        for idx, trk in enumerate(self._tracks):
            replacement = upd_map.get(trk.abs_path)
            if replacement is not None:
                self._tracks[idx] = replacement
                min_row = idx if min_row is None else min(min_row, idx)
                max_row = idx if max_row is None else max(max_row, idx)
        if min_row is not None and max_row is not None:
            self.dataChanged.emit(
                self.index(min_row, 0),
                self.index(max_row, len(self.COLUMNS) - 1),
            )

    def mark_trashed_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        loaded = {t.abs_path for t in self._tracks}
        relevant = abs_paths & loaded
        if not relevant:
            return
        self._trashed_paths.update(relevant)
        if self._tracks:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._tracks) - 1, len(self.COLUMNS) - 1)
            self.dataChanged.emit(top_left, bottom_right)

    def unmark_trashed_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        self._trashed_paths.difference_update(abs_paths)
        if self._tracks:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._tracks) - 1, len(self.COLUMNS) - 1)
            self.dataChanged.emit(top_left, bottom_right)

    def is_trashed(self, abs_path: str) -> bool:
        return abs_path in self._trashed_paths

    def trashed_count(self) -> int:
        return len(self._trashed_paths)

    def active_tracks(self) -> list[Track]:
        if not self._trashed_paths:
            return self._tracks
        return [t for t in self._tracks if t.abs_path not in self._trashed_paths]

    def remove_by_paths(self, abs_paths: set[str]):
        if not abs_paths:
            return
        self.beginResetModel()
        self._tracks = [t for t in self._tracks if t.abs_path not in abs_paths]
        self._trashed_paths.difference_update(abs_paths)
        self.endResetModel()

    def apply_moved_paths(
        self,
        moved_pairs: list[tuple[str, Path]],
        library_root: Optional[Path],
        keep_outside_root: bool = False,
        fallback_root: Optional[Path] = None,
    ):
        if not moved_pairs:
            return
        move_map = {old: new_dst for old, new_dst in moved_pairs}
        lib_resolved = library_root.resolve() if library_root and library_root.exists() else None
        fb_resolved = fallback_root.resolve() if fallback_root and fallback_root.exists() else None
        updated: list[Track] = []
        self.beginResetModel()
        for t in self._tracks:
            new_dst = move_map.get(t.abs_path)
            if new_dst is None:
                updated.append(t)
                continue
            resolved_dst = new_dst.resolve(strict=False)
            new_abs = str(resolved_dst)
            if new_abs != t.abs_path:
                orig_path = self._moved_orig_paths.pop(t.abs_path, t.abs_path)
                if new_abs != orig_path:
                    self._moved_orig_paths[new_abs] = orig_path
                if t.abs_path in self._session_edits:
                    self._session_edits[new_abs] = self._session_edits.pop(t.abs_path)
            if lib_resolved is not None and is_inside_folder(resolved_dst, lib_resolved):
                rel = resolved_dst.relative_to(lib_resolved).as_posix()
                updated.append(
                    dataclasses.replace(t, abs_path=new_abs, rel_path=rel)
                )
            elif keep_outside_root:
                if fb_resolved is not None and is_inside_folder(resolved_dst, fb_resolved):
                    rel = resolved_dst.relative_to(fb_resolved).as_posix()
                else:
                    rel = resolved_dst.name
                updated.append(
                    dataclasses.replace(t, abs_path=new_abs, rel_path=rel)
                )
            # Else moved outside current library folder: omit from table
        self._tracks = updated
        self.endResetModel()

    def track_at(self, row: int) -> Optional[Track]:
        if 0 <= row < len(self._tracks):
            return self._tracks[row]
        return None

    def all_tracks(self) -> list[Track]:
        return self._tracks

    def rowCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._tracks)

    def columnCount(self, parent=QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self.COLUMNS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role=Qt.ItemDataRole.DisplayRole,
    ):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self.COLUMNS):
                return self.COLUMNS[section]
        return None

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if not index.isValid():
            return base
        track = self._tracks[index.row()]
        if track.abs_path not in self._trashed_paths:
            base |= Qt.ItemFlag.ItemIsDragEnabled
            if index.column() in self.COLUMN_TO_TAG_FIELD:
                base |= Qt.ItemFlag.ItemIsEditable
        return base

    def setData(self, index: QModelIndex, value, role=Qt.ItemDataRole.EditRole) -> bool:
        if role != Qt.ItemDataRole.EditRole or not index.isValid():
            return False
        col = index.column()
        field = self.COLUMN_TO_TAG_FIELD.get(col)
        if field is None:
            return False
        track = self._tracks[index.row()]
        if track.abs_path in self._trashed_paths:
            return False

        new_val = str(value).strip() if value is not None else ""
        cur_val = str(self.data(index, Qt.ItemDataRole.EditRole) or "").strip()
        if new_val == cur_val:
            return False

        row = index.row()
        expected_path = track.abs_path
        col_label = self.COLUMNS[col]

        def _emit_if_same(r=row, p=expected_path, lbl=col_label, f=field, v=new_val):
            t_now = self.track_at(r)
            if t_now is not None and t_now.abs_path == p:
                self.tag_edit_requested.emit(r, lbl, f, v)
                return
            for i, cand in enumerate(self._tracks):
                if cand.abs_path == p:
                    self.tag_edit_requested.emit(i, lbl, f, v)
                    return

        QTimer.singleShot(0, _emit_if_same)
        return True

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        track = self._tracks[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.EditRole:
            if col == 0:
                if track.track_num is None:
                    return ""
                return f"{track.track_num}/{track.track_total}" if track.track_total else str(track.track_num)
            if col == 1:
                return track.title
            if col == 2:
                return track.artist
            if col == 3:
                return track.album
            if col == 4:
                return track.genre
            if col == 5:
                return track.language
            if col == 6:
                return track.raw_date or (str(track.year) if track.year is not None else "")
            if col == 11:
                return track.composer
            if col == 13:
                return track.comment
            if col == 14:
                return track.album_artist
            if col == 15:
                if track.disc_num is None:
                    return ""
                return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
            return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                if track.track_num is None:
                    return ""
                if track.disc_num and track.disc_num > 1:
                    base = f"{track.disc_num}-{track.track_num:02d}"
                else:
                    base = str(track.track_num)
                return f"{base}/{track.track_total}" if track.track_total else base
            if col == 1:
                return track.title
            if col == 2:
                return track.artist
            if col == 3:
                return track.album
            if col == 4:
                return track.genre
            if col == 5:
                return track.language
            if col == 6:
                return track.raw_date or (str(track.year) if track.year is not None else "")
            if col == 7:
                return track.fmt
            if col == 8:
                return f"{track.bitrate} kbps" if track.bitrate > 0 else ""
            if col == 9:
                return format_duration(track.duration)
            if col == 10:
                return format_size(track.size)
            if col == 11:
                return track.composer
            if col == 12:
                return format_sample_spec(track)
            if col == 13:
                return track.comment
            if col == 14:
                return track.album_artist
            if col == 15:
                if track.disc_num is None:
                    return ""
                return f"{track.disc_num}/{track.disc_total}" if track.disc_total else str(track.disc_num)
            if col == 16:
                return "✓" if track.has_cover else "—"
            if col == 17:
                return track.abs_path
            if col == 18:
                return track.rg_track_gain
            if col == 19:
                return track.rg_track_peak
            if col == 20:
                return track.rg_album_gain
            if col == 21:
                return track.rg_album_peak
            if col == 22:
                return format_bit_depth(track)
            if col == 23:
                return format_timestamp(track.date_added)
            if col == 24:
                return format_timestamp(track.date_modified)

        is_del = track.abs_path in self._trashed_paths
        session_field = self.COLUMN_TO_TAG_FIELD.get(col) or self.RG_COLUMN_TO_FIELD.get(col)
        edited_orig = (
            self.session_edit_original(track.abs_path, session_field)
            if (session_field and not is_del)
            else None
        )

        if role == Qt.ItemDataRole.BackgroundRole:
            if is_del:
                base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
                bg_color = QColor(96, 30, 36) if base_lightness < 128 else QColor(255, 210, 214)
                return QBrush(bg_color)
            if edited_orig is not None:
                base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
                bg_color = (
                    QColor(217, 119, 6, 55) if base_lightness < 128 else QColor(254, 240, 138, 140)
                )
                return QBrush(bg_color)

        if role == Qt.ItemDataRole.ForegroundRole and is_del:
            base_lightness = QApplication.palette().color(QPalette.ColorRole.Base).lightness()
            fg_color = QColor(255, 168, 168) if base_lightness < 128 else QColor(155, 18, 30)
            return QBrush(fg_color)

        if role == Qt.ItemDataRole.ToolTipRole:
            prefix = "[Moved to Trash — Rescan to clear] " if is_del else ""
            edit_hint = (
                "  (Press F2 to edit)"
                if (col in self.COLUMN_TO_TAG_FIELD and not is_del)
                else ""
            )
            if col == 8 or col == 22:
                spec = format_sample_spec(track)
                tier = "Hi-Res" if track.is_hires else ("Lossless" if track.is_lossless else "Lossy")
                body = " · ".join(p for p in (tier, spec, f"{track.bitrate} kbps" if track.bitrate > 0 else "") if p)
                return prefix + body
            if col in (0, 1, 2, 3, 4, 5, 6, 11, 13, 14, 15, 17):
                val = str(self.data(index, Qt.ItemDataRole.DisplayRole) or "")
                if edited_orig is not None:
                    was_disp = f'"{edited_orig}"' if edited_orig else "(empty)"
                    now_disp = f'"{val}"' if val else "(empty)"
                    return f"Edited this session\nWas: {was_disp}\nNow: {now_disp}"
                text = (prefix + val + edit_hint).strip()
                return text if text else None
            if col in (18, 19, 20, 21):
                val = str(self.data(index, Qt.ItemDataRole.DisplayRole) or "")
                rg_parts = []
                if track.rg_track_gain:
                    rg_parts.append(f"Track Gain: {track.rg_track_gain}")
                if track.rg_track_peak:
                    rg_parts.append(f"Track Peak: {track.rg_track_peak}")
                if track.rg_album_gain:
                    rg_parts.append(f"Album Gain: {track.rg_album_gain}")
                if track.rg_album_peak:
                    rg_parts.append(f"Album Peak: {track.rg_album_peak}")
                body = " · ".join(rg_parts)
                if edited_orig is not None:
                    was_disp = f'"{edited_orig}"' if edited_orig else "(empty)"
                    now_disp = f'"{val}"' if val else "(empty)"
                    diff_txt = f"Edited this session\nWas: {was_disp}\nNow: {now_disp}"
                    return f"{diff_txt}\n{body}" if body else diff_txt
                text = (prefix + body).strip()
                return text if text else None
            if col == 23:
                full = format_timestamp(track.date_added, include_seconds=True)
                return f"{prefix}Date Added (OS): {full}".strip() if full else (prefix.strip() or None)
            if col == 24:
                full = format_timestamp(track.date_modified, include_seconds=True)
                return f"{prefix}Date Modified (OS): {full}".strip() if full else (prefix.strip() or None)
            if is_del:
                return prefix.strip()

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in self.RIGHT_ALIGNED_COLS:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if col in self.CENTER_ALIGNED_COLS:
                return int(Qt.AlignmentFlag.AlignCenter)

        return None


class TrackFilterProxyModel(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.criteria = FilterCriteria()
        self._search_groups: list[list[SearchTerm]] = []
        self._search_cache: dict[tuple, tuple[str, str]] = {}
        self._norm_artist = ""
        self._norm_album = ""
        self._norm_title = ""
        self._norm_composer = ""
        self._norm_comment = ""
        self._norm_isolate = ""
        self._isolate_paths: set[str] = set()
        self._pinned_paths: set[str] = set()
        self._organize_base_dir = ""
        self._organize_pattern = ""

    def set_organize_context(self, base_dir: str, pattern: str):
        self._organize_base_dir = _resolve_base_dir(base_dir)
        self._organize_pattern = (pattern or "").strip()

    def has_active_filters(self) -> bool:
        return self.criteria != FilterCriteria()

    def pinned_count(self) -> int:
        return len(self._pinned_paths)

    def clear_pinned_paths(self):
        self._pinned_paths.clear()

    def unpin_paths(self, paths: set[str] | list[str]):
        if paths:
            self._pinned_paths.difference_update(paths)

    def pin_visible_paths(self, paths: list[str]) -> int:
        """Pin currently visible edited tracks so they don't vanish mid-edit."""
        if not paths or not self.has_active_filters():
            return len(self._pinned_paths)
        if self.criteria.audit == "Edited This Session":
            return len(self._pinned_paths)
        model = self.sourceModel()
        if not isinstance(model, TrackTableModel):
            return len(self._pinned_paths)
        for p in paths:
            src_row = model.row_for_path(p)
            if src_row is None or model.is_trashed(p):
                continue
            proxy_idx = self.mapFromSource(model.index(src_row, 0))
            if proxy_idx.isValid():
                self._pinned_paths.add(p)
        return len(self._pinned_paths)

    def set_criteria(self, criteria: FilterCriteria):
        self.criteria = criteria
        self._pinned_paths.clear()
        self._search_groups = parse_smart_search(criteria.general)
        self._norm_artist = normalize_search_str(criteria.artist)
        self._norm_album = normalize_search_str(criteria.album)
        self._norm_title = normalize_search_str(criteria.title)
        self._norm_composer = normalize_search_str(criteria.composer)
        self._norm_comment = normalize_search_str(criteria.comment)
        self._norm_isolate = normalize_search_str(criteria.isolate_value)
        self._isolate_paths = (
            set(criteria.isolate_value.splitlines())
            if criteria.isolate_field == "paths"
            else set()
        )
        self.invalidateFilter()

    def _get_track_haystack(self, track: Track) -> tuple[str, str]:
        cache_key = (
            id(track),
            track.title,
            track.artist,
            track.album_artist,
            track.album,
            track.genre,
            track.language,
            track.raw_date,
            track.composer,
            track.comment,
            track.rel_path,
        )
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cached
        if len(self._search_cache) > 60000:
            self._search_cache.clear()
        pair = build_track_search_haystack(track)
        self._search_cache[cache_key] = pair
        return pair

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model: TrackTableModel = self.sourceModel()
        track = model.track_at(source_row)
        if track is None:
            return False

        if track.abs_path in self._pinned_paths and not model.is_trashed(track.abs_path):
            return True

        c = self.criteria

        # 1. Format
        if c.fmt != "ALL" and track.fmt != c.fmt:
            return False

        # 2. Language
        if c.language != "ALL":
            if c.language == UNTAGGED_FILTER:
                if track.language.strip():
                    return False
            else:
                target_lang = c.language.lower()
                tokens = [t.lower() for t in _split_tag_tokens(track.language)]
                if target_lang not in tokens and track.language.strip().lower() != target_lang:
                    return False

        # 3. Genre
        if c.genre != "ALL":
            if c.genre == UNTAGGED_FILTER:
                if track.genre.strip():
                    return False
            else:
                target_genre = c.genre.lower()
                tokens = [t.lower() for t in _split_tag_tokens(track.genre)]
                if target_genre not in tokens and track.genre.strip().lower() != target_genre:
                    return False

        # 4. Year range
        if c.year_from is not None:
            if track.year is None or track.year < c.year_from:
                return False
        if c.year_to is not None:
            if track.year is None or track.year > c.year_to:
                return False

        # 5. Audio Quality & Resolution Spec
        spec = c.audio_spec
        if spec and spec != "ALL":
            is_dsd = track.fmt in {"DSF", "DFF"}
            if spec == "Lossless Only" and not track.is_lossless:
                return False
            elif spec == "Hi-Res / DSD Only" and not track.is_hires:
                return False
            elif spec == "Lossy Only" and track.is_lossless:
                return False
            elif spec == "DSD (.dsf / .dff)" and not is_dsd:
                return False
            elif spec == "32-bit" and (track.bit_depth != 32 or is_dsd):
                return False
            elif spec == "24-bit+" and (track.bit_depth < 24 or is_dsd):
                return False
            elif spec == "24-bit" and (track.bit_depth != 24 or is_dsd):
                return False
            elif spec == "16-bit" and (track.bit_depth != 16 or is_dsd):
                return False
            elif spec == "352.8+ kHz (DXD)" and (track.sample_rate < 352800 or is_dsd):
                return False
            elif spec == "192+ kHz" and (track.sample_rate < 192000 or is_dsd):
                return False
            elif spec == "192 kHz" and (track.sample_rate != 192000 or is_dsd):
                return False
            elif spec == "176.4 kHz" and (track.sample_rate != 176400 or is_dsd):
                return False
            elif spec == "96 kHz" and (track.sample_rate != 96000 or is_dsd):
                return False
            elif spec == "88.2+ kHz (Hi-Res)" and (track.sample_rate < 88200 or is_dsd):
                return False
            elif spec == "88.2 kHz" and (track.sample_rate != 88200 or is_dsd):
                return False
            elif spec == "48 kHz" and (track.sample_rate != 48000 or is_dsd):
                return False
            elif spec == "44.1 kHz" and (track.sample_rate != 44100 or is_dsd):
                return False

        # 6. Bitrate range
        if c.bitrate_min is not None and track.bitrate < c.bitrate_min:
            return False
        if c.bitrate_max is not None and (track.bitrate <= 0 or track.bitrate > c.bitrate_max):
            return False

        # 7. Duration range
        if c.dur_min is not None and track.duration < c.dur_min:
            return False
        if c.dur_max is not None and track.duration > c.dur_max:
            return False

        # 8. Missing Tag / Library Audit
        if c.audit != "ALL":
            if c.audit == "Edited This Session" and not model.is_session_edited(track.abs_path):
                return False
            elif c.audit == "Path Out of Sync (Tag → File)":
                if not self._organize_pattern or not is_track_path_out_of_sync(
                    track,
                    self._organize_base_dir,
                    self._organize_pattern,
                    require_inside_base=True,
                ):
                    return False
            elif c.audit == "Missing Year" and track.year is not None:
                return False
            elif c.audit == "Missing Language" and track.language.strip():
                return False
            elif c.audit == "Missing Genre" and track.genre.strip():
                return False
            elif c.audit == "Missing Album" and track.album.strip():
                return False
            elif c.audit == "Missing Artist" and track.artist.strip():
                return False
            elif c.audit == "Missing Album Artist" and track.album_artist.strip():
                return False
            elif c.audit == "Missing Composer" and track.composer.strip():
                return False
            elif c.audit == "Missing Track #" and track.track_num is not None:
                return False
            elif c.audit == "Missing Cover Art" and track.has_cover:
                return False
            elif c.audit == "Has Cover Art" and not track.has_cover:
                return False
            elif c.audit == "Missing ReplayGain" and (
                bool(track.rg_track_gain)
                or bool(track.rg_track_peak)
                or bool(track.rg_album_gain)
                or bool(track.rg_album_peak)
            ):
                return False
            elif c.audit == "Has ReplayGain" and not (
                bool(track.rg_track_gain)
                or bool(track.rg_track_peak)
                or bool(track.rg_album_gain)
                or bool(track.rg_album_peak)
            ):
                return False
            elif c.audit == "Missing Any Core Tag" and (
                track.year is not None
                and bool(track.language.strip())
                and bool(track.genre.strip())
                and bool(track.album.strip())
                and bool(track.artist.strip())
                and bool(track.album_artist.strip())
            ):
                return False
            elif c.audit == "Multiple Artists" and not has_multiple_artists(track):
                return False
            elif c.audit == "Multiple Artists (Suspected)" and not has_suspected_multiple_artists(track):
                return False

        # 9. Field-specific substring filters (accent-tolerant)
        if self._norm_artist:
            if (
                self._norm_artist not in normalize_search_str(track.artist)
                and self._norm_artist not in normalize_search_str(track.album_artist)
            ):
                return False
        if self._norm_album and self._norm_album not in normalize_search_str(track.album):
            return False
        if self._norm_title and self._norm_title not in normalize_search_str(track.title):
            return False
        if self._norm_composer and self._norm_composer not in normalize_search_str(track.composer):
            return False
        if self._norm_comment and self._norm_comment not in normalize_search_str(track.comment):
            return False
        if c.path_sub:
            norm_p = c.path_sub.replace("\\", "/").lower()
            if (
                norm_p not in track.abs_path.replace("\\", "/").lower()
                and norm_p not in track.rel_path.lower()
            ):
                return False

        # 10. Smart Everything Search (accents/punct, OR/|, field:value, year ranges, phrases, -negation)
        if self._search_groups:
            norm_all, folded_all = self._get_track_haystack(track)
            for or_group in self._search_groups:
                if not any(
                    _track_matches_term(track, term, norm_all, folded_all)
                    for term in or_group
                ):
                    return False

        # 11. Column-aware Isolate (Ctrl+I)
        if c.isolate_field:
            if not self._matches_isolate(track, c.isolate_field, c.isolate_value):
                return False

        return True

    def _matches_isolate(self, track: Track, field: str, raw_val: str) -> bool:
        target = self._norm_isolate
        if field in {"artist", "genre", "language", "composer"}:
            val = str(getattr(track, field, "") or "").strip()
            if not target:
                return not val
            if normalize_search_str(val) == target:
                return True
            return any(
                normalize_search_str(tok) == target
                for tok in val.split(";")
                if tok.strip()
            )
        if field in {"title", "album", "album_artist", "comment"}:
            val = str(getattr(track, field, "") or "").strip()
            return (not val) if not target else (normalize_search_str(val) == target)
        if field == "year":
            return (track.year is None) if not raw_val else (str(track.year or "") == raw_val)
        if field == "fmt":
            return track.fmt.upper() == raw_val.upper()
        if field == "sample_rate":
            return str(track.sample_rate) == raw_val
        if field == "bit_depth":
            return str(track.bit_depth) == raw_val
        if field == "has_cover":
            return ("1" if track.has_cover else "0") == raw_val
        if field == "folder":
            return str(Path(track.abs_path).parent).replace("\\", "/").lower() == raw_val
        if field == "paths":
            return track.abs_path in self._isolate_paths
        return True

    @staticmethod
    def _parse_rg_number(text: str) -> tuple[int, float]:
        if not text:
            return (1, 0.0)
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", text)
        if not m:
            return (1, 0.0)
        try:
            return (0, float(m.group(1)))
        except ValueError:
            return (1, 0.0)

    @staticmethod
    def _sort_tuple(track: Track, col: int) -> tuple:
        disc = track.disc_num if track.disc_num is not None else 999999
        trk = track.track_num if track.track_num is not None else 999999
        yr_tie = track.year if track.year is not None else 999999
        art = track.artist.lower()
        alb = track.album.lower()
        ttl = track.title.lower()
        rel = track.rel_path.lower()

        if col == 0:
            return (disc, trk, art, alb, ttl, rel)
        if col == 1:
            return (ttl, art, alb, disc, trk, rel)
        if col == 2:
            return (art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 3:
            return (alb, disc, trk, art, ttl, rel)
        if col == 4:
            return (track.genre.lower(), art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 5:
            return (track.language.lower(), art, yr_tie, alb, disc, trk, ttl, rel)
        if col == 6:
            yr_val = track.year if track.year is not None else -1
            return (yr_val, track.raw_date.lower(), art, alb, disc, trk, ttl, rel)
        if col == 7:
            return (track.fmt, track.bitrate, art, alb, disc, trk, rel)
        if col == 8:
            return (track.bitrate, track.sample_rate, art, alb, disc, trk, rel)
        if col == 9:
            return (track.duration, art, alb, disc, trk, rel)
        if col == 10:
            return (track.size, art, alb, disc, trk, rel)
        if col == 11:
            return (track.composer.lower(), art, yr_tie, alb, disc, trk, rel)
        if col == 12:
            return (track.sample_rate, track.bit_depth, track.bitrate, art, alb, rel)
        if col == 13:
            return (track.comment.lower(), art, alb, disc, trk, rel)
        if col == 14:
            return (track.album_artist.lower(), yr_tie, alb, disc, trk, ttl, rel)
        if col == 15:
            return (disc, trk, alb, art, ttl, rel)
        if col == 16:
            return (0 if track.has_cover else 1, art, alb, disc, trk, rel)
        if col == 17:
            return (track.abs_path.lower(),)
        if col == 18:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_track_gain), art, alb, disc, trk, rel)
        if col == 19:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_track_peak), art, alb, disc, trk, rel)
        if col == 20:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_album_gain), art, alb, disc, trk, rel)
        if col == 21:
            return (*TrackFilterProxyModel._parse_rg_number(track.rg_album_peak), art, alb, disc, trk, rel)
        if col == 22:
            bd = 1 if track.fmt in {"DSF", "DFF"} else track.bit_depth
            return (bd, track.sample_rate, track.bitrate, art, alb, rel)
        if col == 23:
            return (track.date_added, art, alb, disc, trk, rel)
        if col == 24:
            return (track.date_modified, art, alb, disc, trk, rel)
        return (track.abs_path.lower(),)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        model: TrackTableModel = self.sourceModel()
        l_track = model.track_at(left.row())
        r_track = model.track_at(right.row())
        if l_track is None or r_track is None:
            return False
        col = left.column()
        return self._sort_tuple(l_track, col) < self._sort_tuple(r_track, col)

