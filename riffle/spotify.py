import base64
import csv
import difflib
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from riffle.scanner import Track

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")
_SPOTIFY_URL_RE = re.compile(
    r"(?:spotify\.com/(?:embed/|intl-[a-z-]+/|user/[^/\s]+/)*playlist/|spotify:(?:user:[^:\s]+:)?playlist:)([A-Za-z0-9]{22})"
)
_SHORT_SPOTIFY_RE = re.compile(r"https?://(?:spotify\.link|spoti\.fi)/\S+", re.IGNORECASE)
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE
)

_EDITION_PAREN_RE = re.compile(
    r"[\(\[]([^)\]]*(?:remaster|deluxe|edition|version|edit|feat\.?|ft\.?|explicit|bonus|mono|stereo|live|mix|anniversary)[^)\]]*)[\)\]]",
    re.IGNORECASE,
)
_EDITION_DASH_RE = re.compile(
    r"\s*[-–—]\s*(?:\d{4}\s+)?(?:remaster(?:ed)?|deluxe|radio edit|single version|album version|explicit|bonus track|mono|stereo).*$",
    re.IGNORECASE,
)
_FEAT_TAIL_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class SpotifyTrack:
    index: int
    title: str
    artist: str
    album: str = ""
    duration_sec: int = 0


@dataclass
class SpotifyPlaylistResult:
    playlist_id: str
    name: str
    tracks: list[SpotifyTrack]
    source: str  # "embed" or "api"
    truncated_hint: bool = False


@dataclass
class MatchResult:
    spotify_track: SpotifyTrack
    status: str  # "exact", "fuzzy", "missing"
    best_track: Optional[Track]
    score: float
    candidates: list[tuple[Track, float]] = field(default_factory=list)


def resolve_spotify_url(url_or_uri: str, timeout: float = 10.0) -> str:
    raw = url_or_uri.strip()
    m = _SHORT_SPOTIFY_RE.search(raw)
    if not m:
        return raw
    req = urllib.request.Request(m.group(0), headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.geturl() or raw
    except Exception:
        return raw


def extract_spotify_playlist_id(url_or_uri: str) -> str:
    raw = url_or_uri.strip()
    if not raw:
        raise ValueError("Please enter a Spotify playlist link or ID.")
    if _SPOTIFY_ID_RE.match(raw):
        return raw
    m = _SPOTIFY_URL_RE.search(raw)
    if m:
        return m.group(1)
    raise ValueError(
        "Could not recognize a Spotify playlist ID.\n"
        "Expected a URL like https://open.spotify.com/playlist/... or spotify:playlist:..."
    )


def parse_spotify_embed_html(html_text: str, playlist_id: str) -> SpotifyPlaylistResult:
    m = _NEXT_DATA_RE.search(html_text)
    if not m:
        raise ValueError(
            "Could not find playlist data in Spotify's embed page. "
            "Make sure the playlist is public, or use Spotify API credentials."
        )
    try:
        payload = json.loads(m.group(1))
        entity = payload["props"]["pageProps"]["state"]["data"]["entity"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ValueError(f"Unexpected Spotify embed payload structure: {exc}") from exc

    if not isinstance(entity, dict):
        raise ValueError(
            "Spotify returned no playlist data (the playlist may be private, deleted, or unavailable)."
        )

    name = str(entity.get("name") or entity.get("title") or f"Spotify Playlist {playlist_id}").strip()
    raw_tracks = entity.get("trackList") or []
    tracks: list[SpotifyTrack] = []
    for idx, item in enumerate(raw_tracks, start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("name") or "").strip()
        if not title:
            continue
        artists_val = item.get("artists")
        if isinstance(artists_val, list) and artists_val:
            artist = ", ".join(
                str(a.get("name", "")).strip()
                for a in artists_val
                if isinstance(a, dict) and a.get("name")
            )
        else:
            raw_sub = str(item.get("subtitle") or "").replace("\xa0", " ").strip()
            artist = raw_sub
        album = str(item.get("albumName") or "").strip()
        dur_ms = item.get("duration") or item.get("duration_ms") or 0
        try:
            dur_sec = max(0, int(dur_ms) // 1000)
        except (TypeError, ValueError):
            dur_sec = 0
        tracks.append(
            SpotifyTrack(
                index=idx,
                title=title,
                artist=artist,
                album=album,
                duration_sec=dur_sec,
            )
        )

    if not tracks:
        reason = str(entity.get("playabilityReason") or "").strip()
        detail = f" (playlist: '{name}'" + (f", reason: {reason}" if reason else "") + ")"
        raise ValueError(
            f"No tracks were returned by Spotify's public embed{detail}.\n\n"
            "Private, collaborative, or personalized Spotify playlists (Daily Mix, Discover Weekly, "
            "Blend, Liked Songs) cannot be fetched without login. "
            "Make the playlist Public, use Spotify API credentials, or click 'Import CSV...' "
            "with an Exportify CSV export."
        )

    return SpotifyPlaylistResult(
        playlist_id=playlist_id,
        name=name,
        tracks=tracks,
        source="embed",
        truncated_hint=len(tracks) >= 100,
    )


def fetch_spotify_playlist_embed(playlist_id: str, timeout: float = 15.0) -> SpotifyPlaylistResult:
    url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        raise RuntimeError(
            f"Spotify returned HTTP {code}. Make sure the playlist is public."
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error contacting Spotify: {exc.reason}") from exc
    return parse_spotify_embed_html(html_text, playlist_id)


def _spotify_api_get_json(url: str, token: str, timeout: float = 15.0) -> dict:
    import time

    for attempt in range(3):
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": _USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            code = exc.code
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                exc.close()
            except Exception:
                pass
            if code == 429 and attempt < 2:
                try:
                    delay = min(10.0, max(1.0, float(retry_after or 2.0)))
                except ValueError:
                    delay = 2.0
                time.sleep(delay)
                continue
            raise RuntimeError(f"Spotify API HTTP {code} while fetching playlist.") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error contacting Spotify API: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSON from Spotify API: {exc}") from exc
    raise RuntimeError("Spotify API rate limit exceeded.")


def _spotify_api_get_token(client_id: str, client_secret: str, timeout: float = 15.0) -> str:
    creds = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
    body = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode("ascii")
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=body,
        headers={
            "Authorization": f"Basic {creds}",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        code = exc.code
        try:
            exc.close()
        except Exception:
            pass
        raise RuntimeError(
            f"Spotify authentication failed (HTTP {code}). Check Client ID and Client Secret."
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error authenticating with Spotify: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON from Spotify auth endpoint: {exc}") from exc

    token = str(data.get("access_token") or "").strip()
    if not token:
        raise RuntimeError("Spotify did not return an access token.")
    return token


def parse_spotify_api_items(items: list[dict], start_index: int = 1) -> list[SpotifyTrack]:
    out: list[SpotifyTrack] = []
    idx = start_index
    for row in items:
        if not isinstance(row, dict):
            continue
        trk = row.get("track")
        if not isinstance(trk, dict):
            continue
        title = str(trk.get("name") or "").strip()
        if not title:
            continue
        artists = ", ".join(
            str(a.get("name", "")).strip()
            for a in (trk.get("artists") or [])
            if isinstance(a, dict) and a.get("name")
        )
        album_obj = trk.get("album") or {}
        album = str(album_obj.get("name") or "").strip() if isinstance(album_obj, dict) else ""
        try:
            dur_sec = max(0, int(trk.get("duration_ms") or 0) // 1000)
        except (TypeError, ValueError):
            dur_sec = 0
        out.append(
            SpotifyTrack(
                index=idx,
                title=title,
                artist=artists,
                album=album,
                duration_sec=dur_sec,
            )
        )
        idx += 1
    return out


def fetch_spotify_playlist_api(
    playlist_id: str,
    client_id: str,
    client_secret: str,
    timeout: float = 15.0,
) -> SpotifyPlaylistResult:
    token = _spotify_api_get_token(client_id.strip(), client_secret.strip(), timeout=timeout)
    meta = _spotify_api_get_json(
        f"https://api.spotify.com/v1/playlists/{playlist_id}?fields=name",
        token,
        timeout=timeout,
    )
    name = str(meta.get("name") or f"Spotify Playlist {playlist_id}").strip()

    tracks: list[SpotifyTrack] = []
    next_url: Optional[str] = (
        f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks?limit=100&offset=0"
    )
    while next_url:
        page = _spotify_api_get_json(next_url, token, timeout=timeout)
        items = page.get("items") or []
        tracks.extend(parse_spotify_api_items(items, start_index=len(tracks) + 1))
        next_url = page.get("next") or None

    if not tracks:
        raise ValueError("Spotify API returned no tracks for this playlist.")

    return SpotifyPlaylistResult(
        playlist_id=playlist_id,
        name=name,
        tracks=tracks,
        source="api",
        truncated_hint=False,
    )


def fetch_spotify_playlist(
    url_or_uri: str,
    client_id: str = "",
    client_secret: str = "",
    timeout: float = 15.0,
) -> SpotifyPlaylistResult:
    resolved = resolve_spotify_url(url_or_uri, timeout=min(timeout, 10.0))
    playlist_id = extract_spotify_playlist_id(resolved)
    if client_id.strip() and client_secret.strip():
        return fetch_spotify_playlist_api(
            playlist_id, client_id.strip(), client_secret.strip(), timeout=timeout
        )
    return fetch_spotify_playlist_embed(playlist_id, timeout=timeout)


def parse_spotify_csv(csv_path: Path) -> SpotifyPlaylistResult:
    """Parses Exportify / standard Spotify CSV exports into a SpotifyPlaylistResult."""
    import io

    raw_bytes = csv_path.read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            raw_text = raw_bytes.decode("cp1252")
        except UnicodeDecodeError:
            raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
    first_line = raw_text.splitlines()[0] if raw_text.splitlines() else ""
    delim = ";" if (first_line.count(";") > first_line.count(",")) else ","
    reader = csv.DictReader(io.StringIO(raw_text, newline=""), delimiter=delim)
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    col_map = {name.strip().lower(): name for name in reader.fieldnames if name}

    def _pick(*candidates: str) -> Optional[str]:
        for c in candidates:
            if c in col_map:
                return col_map[c]
        return None

    title_col = _pick("track name", "title", "track", "song", "name")
    artist_col = _pick("artist name(s)", "artist name", "artists", "artist")
    album_col = _pick("album name", "album")
    dur_ms_col = _pick("duration (ms)", "track duration (ms)", "duration_ms")
    dur_sec_col = _pick("duration (s)", "duration")

    if not title_col:
        raise ValueError(
            "Could not find a track title column (expected 'Track Name' or 'Title')."
        )

    tracks: list[SpotifyTrack] = []
    for row in reader:
        title = str(row.get(title_col) or "").strip()
        if not title:
            continue
        artist = str(row.get(artist_col) or "").strip() if artist_col else ""
        artist = artist.replace(";", ", ")
        album = str(row.get(album_col) or "").strip() if album_col else ""
        dur_sec = 0
        if dur_ms_col and row.get(dur_ms_col):
            try:
                dur_sec = max(0, int(float(str(row[dur_ms_col]).strip())) // 1000)
            except ValueError:
                dur_sec = 0
        elif dur_sec_col and row.get(dur_sec_col):
            val = str(row[dur_sec_col]).strip()
            if ":" in val:
                parts = val.split(":")
                try:
                    if len(parts) == 3:
                        dur_sec = max(0, int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
                    else:
                        dur_sec = max(0, int(parts[0]) * 60 + int(parts[1]))
                except (ValueError, IndexError):
                    dur_sec = 0
            else:
                try:
                    dur_sec = max(0, int(float(val)))
                except ValueError:
                    dur_sec = 0
        tracks.append(
            SpotifyTrack(
                index=len(tracks) + 1,
                title=title,
                artist=artist,
                album=album,
                duration_sec=dur_sec,
            )
        )

    if not tracks:
        raise ValueError("No tracks found in the selected CSV file.")

    return SpotifyPlaylistResult(
        playlist_id=csv_path.stem,
        name=csv_path.stem,
        tracks=tracks,
        source="csv",
        truncated_hint=False,
    )


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_match_text(text: str) -> str:
    cleaned = _strip_accents(text or "").lower()
    cleaned = _PUNCT_RE.sub(" ", cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def normalize_core_title(title: str) -> str:
    s = _strip_accents(title or "")
    s = _EDITION_PAREN_RE.sub(" ", s)
    s = _EDITION_DASH_RE.sub("", s)
    s = _FEAT_TAIL_RE.sub("", s)
    return normalize_match_text(s)


def _primary_artist(artist: str) -> str:
    if not artist:
        return ""
    part = re.split(r"[,;&/]|(?:\s+(?:feat\.?|ft\.?|featuring|x)\s+)", artist, maxsplit=1, flags=re.IGNORECASE)[0]
    return normalize_match_text(part)


_ARTIST_STOP_WORDS = frozenset({"the", "and", "feat", "ft", "featuring"})


def _artist_tokens(artist: str) -> set[str]:
    norm = normalize_match_text(artist)
    toks = {tok for tok in norm.split() if len(tok) >= 2}
    filtered = toks - _ARTIST_STOP_WORDS
    return filtered or toks


def _quality_rank(track: Track) -> tuple[int, int, int]:
    return (1 if track.is_lossless else 0, 1 if track.is_hires else 0, track.bitrate)


def score_track_match(sp: SpotifyTrack, local: Track) -> float:
    sp_title = normalize_core_title(sp.title) or normalize_match_text(sp.title)
    loc_title = normalize_core_title(local.title) or normalize_match_text(local.title)
    if not sp_title or not loc_title:
        return 0.0

    if sp_title == loc_title:
        title_sim = 1.0
    else:
        title_sim = difflib.SequenceMatcher(None, sp_title, loc_title).ratio()

    sp_artist_full = normalize_match_text(sp.artist)
    loc_artist_full = normalize_match_text(local.artist)
    sp_prim = _primary_artist(sp.artist)
    loc_prim = _primary_artist(local.artist)

    if not sp_artist_full or not loc_artist_full:
        artist_sim = 0.5
    elif sp_artist_full == loc_artist_full or (sp_prim and sp_prim == loc_prim):
        artist_sim = 1.0
    else:
        sp_toks = _artist_tokens(sp.artist)
        loc_toks = _artist_tokens(local.artist)
        tok_overlap = (
            len(sp_toks & loc_toks) / max(1, min(len(sp_toks), len(loc_toks)))
            if sp_toks and loc_toks
            else 0.0
        )
        seq_sim = max(
            difflib.SequenceMatcher(None, sp_artist_full, loc_artist_full).ratio(),
            difflib.SequenceMatcher(None, sp_prim, loc_prim).ratio() if sp_prim and loc_prim else 0.0,
        )
        artist_sim = max(seq_sim, tok_overlap * 0.92)

    dur_adj = 0.0
    if sp.duration_sec > 0 and local.duration > 0:
        diff = abs(sp.duration_sec - local.duration)
        if diff <= 6:
            dur_adj = 0.10
        elif diff <= 15:
            dur_adj = 0.05
        elif diff > 45:
            dur_adj = -0.10
    else:
        dur_adj = 0.04

    score = 0.55 * title_sim + 0.35 * artist_sim + dur_adj
    return max(0.0, min(1.0, score))


def match_spotify_tracks_to_library(
    sp_tracks: list[SpotifyTrack],
    library_tracks: list[Track],
) -> list[MatchResult]:
    by_exact: dict[tuple[str, str], list[Track]] = defaultdict(list)
    by_core_title: dict[str, list[Track]] = defaultdict(list)
    by_artist_tok: dict[str, list[Track]] = defaultdict(list)
    by_title_tok: dict[str, list[Track]] = defaultdict(list)

    for trk in library_tracks:
        ct = normalize_core_title(trk.title) or normalize_match_text(trk.title)
        pa = _primary_artist(trk.artist)
        if ct and pa:
            by_exact[(ct, pa)].append(trk)
        if ct:
            by_core_title[ct].append(trk)
            for tok in ct.split():
                if len(tok) >= 3:
                    by_title_tok[tok].append(trk)
        for tok in _artist_tokens(trk.artist):
            by_artist_tok[tok].append(trk)

    results: list[MatchResult] = []
    for sp in sp_tracks:
        ct = normalize_core_title(sp.title) or normalize_match_text(sp.title)
        pa = _primary_artist(sp.artist)

        pool_map: dict[str, Track] = {}
        for trk in by_exact.get((ct, pa), ()):
            pool_map[trk.abs_path] = trk
        for trk in by_core_title.get(ct, ()):
            pool_map[trk.abs_path] = trk

        if not by_exact.get((ct, pa)):
            for tok in _artist_tokens(sp.artist):
                for trk in by_artist_tok.get(tok, ()):
                    pool_map[trk.abs_path] = trk
            for tok in ct.split():
                if len(tok) >= 3:
                    for trk in by_title_tok.get(tok, ()):
                        pool_map[trk.abs_path] = trk

        if not pool_map and len(library_tracks) <= 400:
            for trk in library_tracks:
                pool_map[trk.abs_path] = trk

        scored: list[tuple[Track, float]] = []
        for trk in pool_map.values():
            sc = score_track_match(sp, trk)
            if sc >= 0.45:
                scored.append((trk, sc))

        scored.sort(key=lambda pair: (round(pair[1], 3), _quality_rank(pair[0])), reverse=True)
        top_candidates = scored[:5]

        if not top_candidates or top_candidates[0][1] < 0.68:
            results.append(
                MatchResult(
                    spotify_track=sp,
                    status="missing",
                    best_track=None,
                    score=top_candidates[0][1] if top_candidates else 0.0,
                    candidates=top_candidates,
                )
            )
        else:
            best_trk, best_score = top_candidates[0]
            status = "exact" if best_score >= 0.92 else "fuzzy"
            results.append(
                MatchResult(
                    spotify_track=sp,
                    status=status,
                    best_track=best_trk,
                    score=best_score,
                    candidates=top_candidates,
                )
            )

    return results


def export_missing_tracks(dest_path: Path, missing: list[SpotifyTrack]):
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.suffix.lower() == ".csv":
        with open(dest_path, "w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["Index", "Artist", "Title", "Album", "Duration"])
            for t in missing:
                mins, secs = divmod(max(0, t.duration_sec), 60)
                writer.writerow([t.index, t.artist, t.title, t.album, f"{mins}:{secs:02d}"])
    else:
        lines = [
            f"{t.artist} - {t.title}" if t.artist else t.title
            for t in missing
        ]
        dest_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
