"""Smart search query parsing, normalization, and track matching."""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from riffle.scanner import Track

QUERY_TOKEN_RE = re.compile(r'(-?)"([^"]*)"|(\S+)')


def parse_search_query(query: str) -> tuple[list[str], list[str]]:
    """Splits a query into (must_include, must_exclude), supporting quotes and -negation."""
    must_include: list[str] = []
    must_exclude: list[str] = []
    for match in QUERY_TOKEN_RE.finditer(query.strip().lower()):
        neg_quote, quoted_body, bare_token = match.groups()
        if quoted_body is not None:
            term = quoted_body.strip()
            if not term:
                continue
            if neg_quote == "-":
                must_exclude.append(term)
            else:
                must_include.append(term)
        elif bare_token:
            if bare_token.startswith("-") and len(bare_token) > 1:
                term = bare_token[1:].strip('"')
                if term:
                    must_exclude.append(term)
            else:
                term = bare_token.strip('"')
                if term:
                    must_include.append(term)
    return must_include, must_exclude


_SMART_FIELD_ALIASES: dict[str, str] = {
    "title": "title",
    "t": "title",
    "artist": "artist",
    "a": "artist",
    "albumartist": "album_artist",
    "aa": "album_artist",
    "album": "album",
    "alb": "album",
    "genre": "genre",
    "g": "genre",
    "lang": "language",
    "language": "language",
    "l": "language",
    "composer": "composer",
    "comp": "composer",
    "comment": "comment",
    "c": "comment",
    "fmt": "fmt",
    "format": "fmt",
    "ext": "fmt",
    "path": "path",
    "folder": "path",
    "file": "path",
    "year": "year",
    "date": "year",
    "y": "year",
    "added": "date_added",
    "created": "date_added",
    "modified": "date_modified",
    "mod": "date_modified",
    "mtime": "date_modified",
}

_SMART_TOKEN_RE = re.compile(
    r'\||'
    r'(?P<spec_neg>-)?(?P<spec_num>\d+(?:\.\d+)?)[\s-]*(?P<spec_unit>khz|kbps|bit)(?=$|[\s|])|'
    r'(?P<neg>-)?(?:(?P<field>[A-Za-z]+):)?(?:"(?P<qval>[^"]*)(?:"|$)|(?P<bval>[^\s|]+))',
    re.IGNORECASE,
)
_YEAR_RANGE_RE = re.compile(r"^(\d{4})-(\d{4})$")
_YEAR_CMP_RE = re.compile(r"^(>=|<=|>|<)(\d{4})$")
_REL_AGE_RE = re.compile(r"^(\d+)(h|d|w|m|y)$", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_ISO_DATE_CMP_RE = re.compile(r"^(>=|<=|>|<)(\d{4}-\d{2}-\d{2})$")
_ISO_DATE_RANGE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})$")
_PUNCT_FOLD_RE = re.compile(r"[/_\-.,()\[\]:;!?&]+")


def _parse_iso_day_bounds(date_str: str) -> Optional[tuple[float, float]]:
    m = _ISO_DATE_RE.match(date_str)
    if not m:
        return None
    try:
        dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        start_ts = dt.timestamp()
        end_ts = (dt + timedelta(days=1)).timestamp() - 1e-6
    except (ValueError, OverflowError, OSError):
        return None
    return start_ts, end_ts


def _parse_timestamp_filter(
    raw_val: str, now_ts: Optional[float] = None
) -> tuple[Optional[float], Optional[float]]:
    """Parse relative ('7d', '24h', 'today', 'yesterday') or ISO date filters into (min_ts, max_ts)."""
    val = raw_val.strip().lower()
    if not val:
        return None, None
    now = time.time() if now_ts is None else now_ts

    if val == "today":
        dt = datetime.fromtimestamp(now)
        start = datetime(dt.year, dt.month, dt.day).timestamp()
        return start, None
    if val == "yesterday":
        dt = datetime.fromtimestamp(now)
        today_start = datetime(dt.year, dt.month, dt.day)
        yest_start = (today_start - timedelta(days=1)).timestamp()
        yest_end = today_start.timestamp() - 1e-6
        return yest_start, yest_end

    rm = _REL_AGE_RE.match(val)
    if rm:
        try:
            amount = int(rm.group(1))
            unit = rm.group(2).lower()
            mult = {
                "h": 3600.0,
                "d": 86400.0,
                "w": 7 * 86400.0,
                "m": 30 * 86400.0,
                "y": 365 * 86400.0,
            }[unit]
            delta = float(amount) * mult
            if not (delta >= 0.0 and delta < 1e15):
                return 0.0, None
            return max(0.0, now - delta), None
        except (ValueError, OverflowError):
            return None, None

    rng = _ISO_DATE_RANGE_RE.match(val)
    if rng:
        b1 = _parse_iso_day_bounds(rng.group(1))
        b2 = _parse_iso_day_bounds(rng.group(2))
        if b1 and b2:
            return min(b1[0], b2[0]), max(b1[1], b2[1])
        return None, None

    cmp_m = _ISO_DATE_CMP_RE.match(val)
    if cmp_m:
        op, dstr = cmp_m.group(1), cmp_m.group(2)
        bounds = _parse_iso_day_bounds(dstr)
        if not bounds:
            return None, None
        day_start, day_end = bounds
        if op == ">=":
            return day_start, None
        if op == ">":
            return day_end + 1e-6, None
        if op == "<=":
            return None, day_end
        if op == "<":
            return None, day_start - 1e-6

    exact = _parse_iso_day_bounds(val)
    if exact:
        return exact

    return None, None


def normalize_search_str(text: str) -> str:
    """Accent-stripped, quote/dash-normalized lowercase string for forgiving search."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    out = stripped.lower()
    out = (
        out.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u00b4", "'")
        .replace("`", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )
    return out


def fold_search_punct(norm_text: str) -> str:
    """Punctuation-folded form: strips apostrophes and turns slashes/dashes into spaces."""
    if not norm_text:
        return ""
    s = norm_text.replace("'", "")
    s = _PUNCT_FOLD_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass(frozen=True)
class SearchTerm:
    field: Optional[str]  # canonical field name or None for everything
    norm: str
    folded: str
    negated: bool = False
    year_min: Optional[int] = None
    year_max: Optional[int] = None
    spec_num: Optional[float] = None
    ts_min: Optional[float] = None
    ts_max: Optional[float] = None


def parse_smart_search(query: str) -> list[list[SearchTerm]]:
    """Parse search query into AND-of-OR groups with field prefixes, year ranges, quotes & negation.

    Examples:
      - 'jazz | blues -live' -> [[jazz, blues], [-live]]
      - 'rock flac OR dsf'   -> [[rock], [flac, dsf]]
      - 'artist:"pink floyd" year:1970-1979' -> [[artist:pink floyd], [year:1970-1979]]
    """
    raw = query.strip()
    if not raw:
        return []

    groups: list[list[SearchTerm]] = []
    pending_or = False

    for m in _SMART_TOKEN_RE.finditer(raw):
        tok = m.group(0)
        if tok == "|":
            if groups:
                pending_or = True
            continue

        spec_unit = m.group("spec_unit")
        if spec_unit is not None:
            unit_l = spec_unit.lower()
            try:
                num_val = float(m.group("spec_num"))
            except (TypeError, ValueError):
                continue
            spec_field = f"_spec_{unit_l}"
            norm_tok = normalize_search_str(f"{m.group('spec_num')}{unit_l}")
            term = SearchTerm(
                field=spec_field,
                norm=norm_tok,
                folded=fold_search_punct(norm_tok),
                negated=bool(m.group("spec_neg")),
                spec_num=num_val,
            )
            if pending_or and groups:
                groups[-1].append(term)
                pending_or = False
            else:
                groups.append([term])
                pending_or = False
            continue

        neg = bool(m.group("neg"))
        raw_field = m.group("field")
        qval = m.group("qval")
        bval = m.group("bval")

        # Standalone uppercase OR acts as boolean OR (lowercase 'or' searches normally, e.g. 'dead or alive')
        if not neg and raw_field is None and qval is None and bval == "OR":
            if groups:
                pending_or = True
            continue

        # Ignore bare dangling field prefix while typing (e.g. 'artist:' before typing a name)
        if raw_field is None and qval is None and bval and bval.endswith(":"):
            if bval[:-1].lower() in _SMART_FIELD_ALIASES:
                continue

        val_raw = qval if qval is not None else (bval or "")
        field_key: Optional[str] = None
        if raw_field is not None:
            mapped = _SMART_FIELD_ALIASES.get(raw_field.lower())
            if mapped is not None:
                field_key = mapped
            else:
                # Unknown prefix (e.g. 're:zero' or 'http:foo'): treat entire token as general text
                val_raw = f"{raw_field}:{val_raw}"

        norm_val = normalize_search_str(val_raw).strip()
        if not norm_val:
            continue
        folded_val = fold_search_punct(norm_val)

        # Standalone unquoted quality keywords match exact audio flags (never polluting general text)
        if field_key is None and qval is None and norm_val in {"lossless", "lossy", "hires", "hi-res", "dsd"}:
            field_key = "_spec_quality"
            if norm_val == "hi-res":
                norm_val = "hires"
                folded_val = "hires"

        y_min: Optional[int] = None
        y_max: Optional[int] = None
        if field_key == "year":
            rm = _YEAR_RANGE_RE.match(norm_val)
            cm = _YEAR_CMP_RE.match(norm_val)
            if rm:
                y1, y2 = int(rm.group(1)), int(rm.group(2))
                y_min, y_max = (min(y1, y2), max(y1, y2))
            elif cm:
                op, yr = cm.group(1), int(cm.group(2))
                if op == ">=":
                    y_min = yr
                elif op == ">":
                    y_min = yr + 1
                elif op == "<=":
                    y_max = yr
                elif op == "<":
                    y_max = yr - 1

        ts_min: Optional[float] = None
        ts_max: Optional[float] = None
        if field_key in ("date_added", "date_modified"):
            ts_min, ts_max = _parse_timestamp_filter(norm_val)

        term = SearchTerm(
            field=field_key,
            norm=norm_val,
            folded=folded_val,
            negated=neg,
            year_min=y_min,
            year_max=y_max,
            ts_min=ts_min,
            ts_max=ts_max,
        )
        if pending_or and groups:
            groups[-1].append(term)
            pending_or = False
        else:
            groups.append([term])
            pending_or = False

    return groups


def build_track_search_haystack(track: Track) -> tuple[str, str]:
    """Build (accent_normalized, punctuation_folded) searchable haystack from real tags and path."""
    raw = (
        f"{track.title} {track.artist} {track.album_artist} {track.album} "
        f"{track.composer} {track.genre} {track.language} {track.comment} "
        f"{track.raw_date} {track.fmt} {track.rel_path}"
    )
    norm = normalize_search_str(raw)
    return norm, fold_search_punct(norm)


def _match_text_pair(term: SearchTerm, norm_text: str, folded_text: str) -> bool:
    if term.norm in norm_text:
        return True
    if term.folded and term.folded in folded_text:
        return True
    return False


def _track_matches_term(track: Track, term: SearchTerm, norm_all: str, folded_all: str) -> bool:
    if term.field is None:
        matched = _match_text_pair(term, norm_all, folded_all)
    elif term.field == "_spec_khz":
        matched = (
            term.spec_num is not None
            and track.sample_rate > 0
            and abs((track.sample_rate / 1000.0) - term.spec_num) < 0.05
        )
    elif term.field == "_spec_bit":
        eff_bd = 1 if track.fmt in {"DSF", "DFF"} else track.bit_depth
        matched = (
            term.spec_num is not None
            and eff_bd > 0
            and eff_bd == int(round(term.spec_num))
        )
    elif term.field == "_spec_kbps":
        matched = (
            term.spec_num is not None
            and track.bitrate > 0
            and track.bitrate == int(round(term.spec_num))
        )
    elif term.field == "_spec_quality":
        if term.norm == "lossless":
            matched = bool(track.is_lossless)
        elif term.norm == "lossy":
            matched = not track.is_lossless
        elif term.norm == "hires":
            matched = bool(track.is_hires)
        elif term.norm == "dsd":
            matched = track.fmt in {"DSF", "DFF"}
        else:
            matched = False
    elif term.field == "fmt" and term.norm == "dsd":
        matched = track.fmt in {"DSF", "DFF"}
    elif term.field == "year":
        if term.year_min is not None or term.year_max is not None:
            if track.year is None:
                matched = False
            else:
                matched = True
                if term.year_min is not None and track.year < term.year_min:
                    matched = False
                if term.year_max is not None and track.year > term.year_max:
                    matched = False
        else:
            yr_text = normalize_search_str(f"{track.raw_date} {track.year or ''}")
            matched = _match_text_pair(term, yr_text, fold_search_punct(yr_text))
    elif term.field in ("date_added", "date_modified"):
        ts = float(getattr(track, term.field, 0.0) or 0.0)
        if term.ts_min is not None or term.ts_max is not None:
            if ts <= 0:
                matched = False
            else:
                matched = True
                if term.ts_min is not None and ts < term.ts_min:
                    matched = False
                if term.ts_max is not None and ts > term.ts_max:
                    matched = False
        elif ts <= 0:
            matched = False
        else:
            try:
                ts_text = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
            except (OSError, OverflowError, ValueError):
                ts_text = ""
            nv = normalize_search_str(ts_text)
            matched = _match_text_pair(term, nv, fold_search_punct(nv))
    else:
        if term.field == "artist":
            raw_val = f"{track.artist} {track.album_artist}"
        elif term.field == "path":
            raw_val = f"{track.rel_path} {track.abs_path}"
        else:
            raw_val = str(getattr(track, term.field, "") or "")
        nv = normalize_search_str(raw_val)
        matched = _match_text_pair(term, nv, fold_search_punct(nv))
    return (not matched) if term.negated else matched

