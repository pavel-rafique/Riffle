"""Online Auto-Tagger & Universal Tag Lookup engine for Riffle.

Zero extra third-party dependencies (stdlib urllib/json only).
Supports:
- Configurable Tagging Rules (persisted in QSettings) with built-in presets
- Free structured databases: MusicBrainz WS/2, iTunes Search API, Deezer API, Cover Art Archive
- First-class Gemini API with Google Search Grounding (single track, album batch, & hybrid enhance)
- Deep query builder for messy filenames / blank tags
- Deterministic post-normalization enforcing Riffle's Universal Standard
"""

from __future__ import annotations

import concurrent.futures
import difflib
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from PyQt6.QtCore import QSettings, QThread, pyqtSignal

from riffle import __version__
from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload, prepare_artwork_payload_from_bytes

_MB_USER_AGENT = f"Riffle/{__version__} (https://github.com/pavel-rafique/Riffle)"
_HTTP_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

TAG_LOOKUP_FIELDS: tuple[tuple[str, str], ...] = (
    ("title", "Title"),
    ("artist", "Artist"),
    ("album_artist", "Album Artist"),
    ("album", "Album"),
    ("date", "Year / Date"),
    ("genre", "Genre"),
    ("language", "Language"),
    ("composer", "Composer"),
    ("track_num", "Track #"),
    ("disc_num", "Disc #"),
)

TAG_LOOKUP_FIELD_LABELS: dict[str, str] = dict(TAG_LOOKUP_FIELDS)

SOURCE_MODES: tuple[tuple[str, str], ...] = (
    ("hybrid", "Free DBs + Gemini Enhance"),
    ("gemini", "Gemini (Google Search)"),
    ("deep", "Deep Search"),
    ("deep_gemini", "Deep Search (Gemini Only)"),
    ("free_all", "Free DBs (MusicBrainz + iTunes + Deezer)"),
    ("musicbrainz", "MusicBrainz Only"),
    ("itunes", "iTunes Only"),
    ("deezer", "Deezer Only"),
)

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash-lite"

GEMINI_MODEL_SUGGESTIONS: tuple[str, ...] = (
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-3.1-pro-preview",
    "gemini-2.5-pro",
)

_GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
)

# Band / duo / artist names containing &, /, +, or commas that must NEVER be split
PROTECTED_ARTISTS: tuple[str, ...] = (
    "AC/DC",
    "Simon & Garfunkel",
    "Earth, Wind & Fire",
    "Tyler, The Creator",
    "Florence + The Machine",
    "Crosby, Stills & Nash",
    "Crosby, Stills, Nash & Young",
    "Hall & Oates",
    "Daryl Hall & John Oates",
    "Above & Beyond",
    "Kool & The Gang",
    "Sly & The Family Stone",
    "Mumford & Sons",
    "Brooks & Dunn",
    "Belle & Sebastian",
    "Hootie & The Blowfish",
    "Ike & Tina Turner",
    "Sonny & Cher",
    "Ashford & Simpson",
    "Captain & Tennille",
    "Tegan & Sara",
    "Angus & Julia Stone",
    "She & Him",
    "Chase & Status",
    "Disclosure & Friend Within",
    "Grover Washington, Jr.",
    "Sammy Davis, Jr.",
    "Harry Connick, Jr.",
    "Hank Williams, Jr.",
    "Ray Parker, Jr.",
    "Bob Marley & The Wailers",
    "Tom Petty & The Heartbreakers",
    "Bruce Springsteen & The E Street Band",
    "Huey Lewis & The News",
    "Echo & The Bunnymen",
    "Siouxsie & The Banshees",
    "Smokey Robinson & The Miracles",
    "Martha & The Vandellas",
    "Gladys Knight & The Pips",
    "Derek & The Dominos",
    "Nick Cave & The Bad Seeds",
    "Prince & The Revolution",
    "KC & The Sunshine Band",
    "Joan Jett & The Blackhearts",
    "Emerson, Lake & Palmer",
    "Peter, Paul & Mary",
    "Blood, Sweat & Tears",
    "Salim-Sulaiman",
    "Salim–Sulaiman",
    "Vishal-Shekhar",
    "Vishal–Shekhar",
    "Shankar-Ehsaan-Loy",
    "Shankar–Ehsaan–Loy",
    "Sachin-Jigar",
    "Sachin–Jigar",
    "Ajay-Atul",
    "Ajay–Atul",
    "Jatin-Lalit",
    "Jatin–Lalit",
    "Nadeem-Shravan",
    "Nadeem–Shravan",
    "Laxmikant-Pyarelal",
    "Laxmikant–Pyarelal",
    "Kalyanji-Anandji",
    "Kalyanji–Anandji",
    "Meet Bros",
    "Sajid-Wajid",
    "Sajid–Wajid",
)

_PROTECTED_LOWER_MAP: dict[str, str] = {a.lower(): a for a in PROTECTED_ARTISTS}

# ISO 639-1 / 639-2 / 639-3 and common aliases -> Riffle standard English names
_LANGUAGE_MAP: dict[str, str] = {
    "en": "English",
    "eng": "English",
    "english": "English",
    "bn": "Bangla",
    "ben": "Bangla",
    "bangla": "Bangla",
    "bengali": "Bangla",
    "hi": "Hindi",
    "hin": "Hindi",
    "hindi": "Hindi",
    "ur": "Urdu",
    "urd": "Urdu",
    "urdu": "Urdu",
    "pa": "Punjabi",
    "pan": "Punjabi",
    "punjabi": "Punjabi",
    "ta": "Tamil",
    "tam": "Tamil",
    "tamil": "Tamil",
    "te": "Telugu",
    "tel": "Telugu",
    "telugu": "Telugu",
    "ml": "Malayalam",
    "mal": "Malayalam",
    "malayalam": "Malayalam",
    "kn": "Kannada",
    "kan": "Kannada",
    "kannada": "Kannada",
    "mr": "Marathi",
    "mar": "Marathi",
    "marathi": "Marathi",
    "gu": "Gujarati",
    "guj": "Gujarati",
    "gujarati": "Gujarati",
    "ja": "Japanese",
    "jpn": "Japanese",
    "japanese": "Japanese",
    "ko": "Korean",
    "kor": "Korean",
    "korean": "Korean",
    "zh": "Chinese",
    "zho": "Chinese",
    "chi": "Chinese",
    "cmn": "Mandarin",
    "yue": "Cantonese",
    "chinese": "Chinese",
    "mandarin": "Mandarin",
    "cantonese": "Cantonese",
    "es": "Spanish",
    "spa": "Spanish",
    "spanish": "Spanish",
    "fr": "French",
    "fra": "French",
    "fre": "French",
    "french": "French",
    "de": "German",
    "deu": "German",
    "ger": "German",
    "german": "German",
    "it": "Italian",
    "ita": "Italian",
    "italian": "Italian",
    "pt": "Portuguese",
    "por": "Portuguese",
    "portuguese": "Portuguese",
    "ru": "Russian",
    "rus": "Russian",
    "russian": "Russian",
    "ar": "Arabic",
    "ara": "Arabic",
    "arabic": "Arabic",
    "fa": "Persian",
    "fas": "Persian",
    "per": "Persian",
    "persian": "Persian",
    "tr": "Turkish",
    "tur": "Turkish",
    "turkish": "Turkish",
    "sv": "Swedish",
    "swe": "Swedish",
    "no": "Norwegian",
    "nor": "Norwegian",
    "id": "Indonesian",
    "ind": "Indonesian",
    "th": "Thai",
    "tha": "Thai",
    "vi": "Vietnamese",
    "vie": "Vietnamese",
    "zxx": "Instrumental",
    "inst": "Instrumental",
    "instrumental": "Instrumental",
    "mul": "",
    "und": "",
}

_GENRE_CANONICAL: dict[str, str] = {
    "hip hop": "Hip-Hop",
    "hip-hop": "Hip-Hop",
    "hip-hop/rap": "Hip-Hop",
    "rap/hip-hop": "Hip-Hop",
    "hip hop/rap": "Hip-Hop",
    "r&b/soul": "R&B",
    "rnb": "R&B",
    "rhythm and blues": "R&B",
    "original motion picture soundtrack": "Soundtrack",
    "motion picture soundtrack": "Soundtrack",
    "film soundtrack": "Soundtrack",
    "movie soundtrack": "Soundtrack",
    "soundtracks": "Soundtrack",
    "ost": "Soundtrack",
    "score": "Soundtrack",
    "film score": "Soundtrack",
    "bollywood": "Bollywood",
    "indian pop": "Pop",
    "hindi": "Bollywood",
    "alt rock": "Alternative Rock",
    "alternative": "Alternative",
    "prog rock": "Progressive Rock",
    "progressive rock": "Progressive Rock",
    "classic rock": "Classic Rock",
    "hard rock": "Hard Rock",
    "soft rock": "Soft Rock",
    "indie rock": "Indie Rock",
    "synth-pop": "Synthpop",
    "synth pop": "Synthpop",
    "electronica": "Electronic",
    "edm": "Electronic",
    "lo-fi": "Lo-Fi",
    "lofi": "Lo-Fi",
    "k-pop": "K-Pop",
    "kpop": "K-Pop",
    "j-pop": "J-Pop",
    "jpop": "J-Pop",
}

_VERBOSE_ALBUM_SUFFIX_RE = re.compile(
    r"\s*[\(\[](?:Original\s+(?:Motion\s+Picture\s+|Television\s+|Drama\s+|Game\s+|Series\s+|Netflix\s+)?Soundtrack"
    r"|Original\s+Film\s+Score"
    r"|Music\s+from\s+the\s+Motion\s+Picture"
    r"|OST)[\)\]]\s*$",
    re.IGNORECASE,
)

_NOISY_TITLE_BRACKETS_RE = re.compile(
    r"\s*[\(\[](?:official\s+(?:audio|video|music\s+video|lyric\s+video|mv)"
    r"|lyric\s+video|lyrics|hd|4k|hq|320\s*kbps|256\s*kbps|192\s*kbps|128\s*kbps|flac|lossless"
    r"|full\s+song|audio|video|pagalworld(?:\.\w+)?|djpunjab(?:\.\w+)?|mp3skull|songs\.pk"
    r"|youtube|yt|download)[^)\]]*[\)\]]",
    re.IGNORECASE,
)

_NOISY_BITRATE_WORD_RE = re.compile(
    r"(?:[\s._-]+(?:320\s*kbps|256\s*kbps|192\s*kbps|128\s*kbps|official\s+(?:audio|video)|pagalworld|djpunjab|songs\.pk|full\s+song))+\s*$",
    re.IGNORECASE,
)

_LEADING_TRACK_NUM_RE = re.compile(r"^\s*(?:\d{1,2}[-.])?\d{1,3}\s*[-._)]\s+")
_FEAT_PAREN_RE = re.compile(
    r"\s*[\(\[](?:feat\.?|ft\.?|featuring)\s+([^)\]]+)[\)\]]",
    re.IGNORECASE,
)
_FEAT_INLINE_RE = re.compile(
    r"\s+(?:feat\.?|ft\.?|featuring)\s+(.+)$",
    re.IGNORECASE,
)
_REMASTER_HINT_RE = re.compile(
    r"\b(?:remaster(?:ed)?|reissue|anniversary|deluxe|expanded|collector'?s|special\s+edition|bonus)\b",
    re.IGNORECASE,
)
_SOUNDTRACK_HINT_RE = re.compile(
    r"\b(?:soundtrack|ost|motion\s+picture|film\s+score|bollywood|natok|drama|anime|game\s+music|original\s+score)\b",
    re.IGNORECASE,
)
_GENERIC_TITLE_RE = re.compile(
    r"^(?:track\s*\d+|audio\s*track\s*\d*|untitled\s*\d*|song\s*\d+|\d{1,3})$",
    re.IGNORECASE,
)
_GENERIC_ARTIST_RE = re.compile(
    r"^(?:unknown(?:\s+artist)?|various(?:\s+artists)?|artist|none|n/a|va)$",
    re.IGNORECASE,
)

_LAST_MB_CALL_TS: float = 0.0
_MB_RATE_LOCK = threading.Lock()
_COVER_ART_CACHE: OrderedDict[str, ArtworkPayload] = OrderedDict()
_COVER_ART_LOCK = threading.Lock()
_COVER_ART_CACHE_MAX = 96


# ---------------------------------------------------------------------------
# Tagging Rules Engine
# ---------------------------------------------------------------------------


@dataclass
class TagLookupRules:
    """User-configurable rules governing all online/AI lookups (single-field, full, & album)."""

    # 1. Title
    clean_title_noise: bool = True
    feat_style: str = "artist"  # "artist" (Style 1: move to Artist) | "title" (Style 2: keep in Title)

    # 2. Artist
    composer_in_artist: str = "never"  # "never" | "instrumental" | "always"

    # 3. Album Artist
    ost_single_album_artist: str = "composer"  # "composer" | "various_artists" | "lead_artist" | "keep_source"
    ost_multi_album_artist: str = "various_artists"  # "various_artists" | "joint_3" | "primary_composer" | "keep_source"
    joint_album_artist: str = "natural"  # "natural" ("A & B" / "A, B & C") | "semicolon" | "various_artists"

    # 4. Year / Date
    date_source: str = "original"  # "original" | "remaster" | "keep_existing"
    date_format: str = "full"  # "full" (YYYY-MM-DD, fallback YYYY) | "year_only" (YYYY)

    # 5. Language
    bengali_name: str = "Bangla"  # "Bangla" | "Bengali"

    # 6. Genre, Album & Track/Disc
    soundtrack_subgenre: bool = True
    clean_verbose_album_suffixes: bool = True
    track_disc_format: str = "with_total"  # "with_total" (3/10, 1/2) | "number_only" (3, 1) | "keep_existing"
    single_disc_mode: str = "multi_only"  # "multi_only" (blank on 1-disc) | "always" (1/1 or 1)

    # 7. Cover Art
    cover_art_policy: str = "missing_only"  # "missing_only" | "never" | "always"

    # 8. Gemini & Custom Rules
    custom_gemini_rules: str = ""
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_use_search: bool = True
    hybrid_fallback_threshold: int = 70

    @classmethod
    def preset(cls, name: str, base: Optional["TagLookupRules"] = None) -> "TagLookupRules":
        """Returns a named built-in preset while preserving Gemini API credentials from `base`."""
        keep = {
            "gemini_api_key": base.gemini_api_key if base else "",
            "gemini_model": base.gemini_model if base else DEFAULT_GEMINI_MODEL,
            "gemini_use_search": base.gemini_use_search if base else True,
            "hybrid_fallback_threshold": base.hybrid_fallback_threshold if base else 70,
        }
        if name == "soundtrack":
            return cls(
                clean_title_noise=True,
                feat_style="artist",
                composer_in_artist="instrumental",
                ost_single_album_artist="composer",
                ost_multi_album_artist="various_artists",
                joint_album_artist="natural",
                date_source="original",
                date_format="full",
                bengali_name="Bangla",
                soundtrack_subgenre=True,
                clean_verbose_album_suffixes=True,
                track_disc_format="with_total",
                single_disc_mode="multi_only",
                cover_art_policy="missing_only",
                custom_gemini_rules="",
                **keep,
            )
        if name == "minimal":
            return cls(
                clean_title_noise=True,
                feat_style="artist",
                composer_in_artist="never",
                ost_single_album_artist="composer",
                ost_multi_album_artist="various_artists",
                joint_album_artist="natural",
                date_source="original",
                date_format="year_only",
                bengali_name="Bangla",
                soundtrack_subgenre=False,
                clean_verbose_album_suffixes=True,
                track_disc_format="with_total",
                single_disc_mode="multi_only",
                cover_art_policy="never",
                custom_gemini_rules="",
                **keep,
            )
        # Default: "universal"
        return cls(custom_gemini_rules="", **keep)

    @classmethod
    def from_preset_dict(
        cls, data: dict[str, Any], base: Optional["TagLookupRules"] = None
    ) -> "TagLookupRules":
        """Builds TagLookupRules from a saved custom preset dict while preserving Gemini API credentials."""
        defaults = asdict(cls())
        kwargs: dict[str, Any] = {}
        cred_keys = {"gemini_api_key", "gemini_model", "gemini_use_search", "hybrid_fallback_threshold"}
        for k, def_val in defaults.items():
            if k in cred_keys:
                kwargs[k] = getattr(base, k, def_val) if base is not None else def_val
                continue
            if k in data:
                val = data[k]
                if isinstance(def_val, bool):
                    kwargs[k] = bool(val)
                elif isinstance(def_val, int):
                    try:
                        kwargs[k] = int(val)
                    except (TypeError, ValueError):
                        kwargs[k] = def_val
                else:
                    kwargs[k] = str(val) if val is not None else def_val
            else:
                kwargs[k] = def_val
        return cls(**kwargs)

    def to_preset_dict(self) -> dict[str, Any]:
        """Serializes rule options (including custom_gemini_rules, excluding API credentials) for custom presets."""
        d = asdict(self)
        for cred_k in ("gemini_api_key", "gemini_model", "gemini_use_search", "hybrid_fallback_threshold"):
            d.pop(cred_k, None)
        return d

    def to_settings(self, settings: QSettings) -> None:
        data = asdict(self)
        for k, v in data.items():
            settings.setValue(f"tag_lookup_rules/{k}", v)
        settings.sync()

    @classmethod
    def from_settings(cls, settings: Optional[QSettings]) -> "TagLookupRules":
        if settings is None:
            return cls()
        defaults = cls()
        kwargs: dict[str, Any] = {}
        for k, default_val in asdict(defaults).items():
            raw = settings.value(f"tag_lookup_rules/{k}", default_val)
            if isinstance(default_val, bool):
                if isinstance(raw, str):
                    kwargs[k] = raw.strip().lower() in {"1", "true", "yes", "on"}
                else:
                    kwargs[k] = bool(raw)
            elif isinstance(default_val, int):
                try:
                    kwargs[k] = int(raw)
                except (TypeError, ValueError):
                    kwargs[k] = default_val
            else:
                kwargs[k] = str(raw) if raw is not None else default_val
        return cls(**kwargs)

    def to_gemini_instructions(self) -> str:
        """Compiles all active structured rules + custom free-text rules into Gemini prompt instructions."""
        lines: list[str] = [
            "Follow these exact tagging rules:",
            f"- Title: {'Clean noisy bitrate/YouTube/website suffixes and leading track numbers.' if self.clean_title_noise else 'Preserve original title wording.'} "
            + (
                "Move featured artists (feat./ft.) OUT of Title and into the artists array (Style 1)."
                if self.feat_style == "artist"
                else "Keep featured artists as '(feat. ...)' in Title and list only main artist(s) in artists (Style 2)."
            ),
            "- Artists: Return each individual performer as a separate string in the `artists` array (never split real band/duo names like AC/DC, Simon & Garfunkel, Earth, Wind & Fire, Salim-Sulaiman, or suffixes like Grover Washington, Jr.).",
        ]
        if self.composer_in_artist == "always":
            lines.append("- Composer in Artist: Include the composer(s) in `artists` as well if not already listed.")
        elif self.composer_in_artist == "instrumental":
            lines.append("- Composer in Artist: Include the composer in `artists` ONLY for Instrumental or Classical tracks; for vocal songs list singers/performers only.")
        else:
            lines.append("- Composer in Artist: Do NOT add composers to `artists` unless they actually perform/sing on the track.")

        ost_single_desc = {
            "composer": "Set `album_artist` to the Music Director / Composer (e.g. A. R. Rahman, Hans Zimmer).",
            "various_artists": "Set `album_artist` to 'Various Artists'.",
            "lead_artist": "Set `album_artist` to the primary/lead performer.",
            "keep_source": "Keep the official release's album artist credit.",
        }.get(self.ost_single_album_artist, "Set `album_artist` to the Composer.")
        ost_multi_desc = {
            "various_artists": "Set `album_artist` to 'Various Artists'.",
            "joint_3": "For 2-3 composers use 'A & B' or 'A, B & C'; for 4+ use 'Various Artists'.",
            "semicolon": "Separate composers with '; ' (e.g. 'A; B').",
            "primary_composer": "Set `album_artist` to the primary/first composer.",
            "keep_source": "Keep the official release's album artist credit.",
        }.get(self.ost_multi_album_artist, "Set `album_artist` to 'Various Artists'.")
        joint_desc = {
            "natural": "Use 'A & B' for 2 artists or 'A, B & C' for 3 artists (4+ -> 'Various Artists').",
            "semicolon": "Separate with '; ' (e.g. 'A; B').",
            "various_artists": "Use 'Various Artists'.",
        }.get(self.joint_album_artist, "Use 'A & B' for 2 artists.")

        lines.extend(
            [
                f"- Album Artist (Single-Composer Film/Drama/Game OST — ONE composer/music director composed ALL songs on the entire soundtrack album): {ost_single_desc}",
                f"- Album Artist (Multi-Composer OST / Compilation — DIFFERENT tracks across the full soundtrack album have different composers, even if THIS single track has only 1 composer): {ost_multi_desc} IMPORTANT: For any soundtrack, verify the composers of the ENTIRE soundtrack album (not just this track), set `is_multi_composer_ost` to true/false accordingly, and list all composers across the album in `album_composers` (while keeping `composers` as THIS track's composer(s) only).",
                f"- Album Artist (2-3 Artist Joint Album): {joint_desc}",
                f"- Release Date: Always return BOTH `original_date` AND `release_date` (specific edition/remaster date if different). For `original_date`, ALWAYS use the original release date of the ALBUM the song belongs to (so all tracks on an album share the exact same date — do NOT use an earlier pre-release lead-single date); use the single release date ONLY if the song was released solely as a standalone single and never on an album. Use strict YYYY-MM-DD (or YYYY if month/day unknown). User prefers: {'Original Release Date' if self.date_source == 'original' else 'Remaster/Reissue Edition Date' if self.date_source == 'remaster' else 'Keep existing if valid'} in {'YYYY-MM-DD' if self.date_format == 'full' else 'YYYY only'} format.",
                f"- Language: Use full English language names (e.g. '{self.bengali_name}', 'Hindi', 'English', 'Japanese', 'Korean', 'Instrumental'). For bilingual songs return multiple entries in `languages`.",
                "- Composer: Populate `composers` accurately, especially for film/drama/game soundtracks, classical, and instrumental tracks.",
                f"- Genre: Return 1-3 clean standard genres in `genres`. Always use 'Soundtrack' (never 'Original Motion Picture Soundtrack'). "
                + (
                    "For regional/category soundtracks, include a concise second genre like 'Bollywood', 'Bangla', 'Anime', 'K-Drama', or 'Game' when appropriate."
                    if self.soundtrack_subgenre
                    else "Keep soundtrack genre as plain 'Soundtrack' without regional sub-genres."
                ),
                f"- Album: {'Drop verbose suffixes like (Original Motion Picture Soundtrack).' if self.clean_verbose_album_suffixes else 'Preserve official album title suffixes.'}",
                "- Track & Disc Numbers: Always populate `track_num`, `track_total` (total tracks on that disc/album), `disc_num`, and `disc_total` whenever known.",
            ]
        )
        custom = (self.custom_gemini_rules or "").strip()
        if custom:
            lines.append(f"- User Custom Rules (HIGH PRIORITY): {custom}")
        return "\n".join(lines)


def load_custom_rule_presets(settings: Optional[QSettings]) -> dict[str, dict[str, Any]]:
    """Loads saved custom TagLookupRules presets from QSettings."""
    if settings is None:
        return {}
    raw = settings.value("tag_lookup_custom_presets", "", type=str) or ""
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {
                str(k).strip(): v
                for k, v in parsed.items()
                if str(k).strip() and isinstance(v, dict)
            }
    except Exception:
        pass
    return {}


def save_custom_rule_preset(
    settings: Optional[QSettings], name: str, rules: TagLookupRules
) -> dict[str, dict[str, Any]]:
    """Saves or overwrites a named custom TagLookupRules preset in QSettings (excluding API key)."""
    clean = (name or "").strip()
    presets = load_custom_rule_presets(settings)
    if not clean or settings is None:
        return presets
    presets[clean] = rules.to_preset_dict()
    settings.setValue("tag_lookup_custom_presets", json.dumps(presets, ensure_ascii=False))
    settings.sync()
    return presets


def delete_custom_rule_preset(
    settings: Optional[QSettings], name: str
) -> dict[str, dict[str, Any]]:
    """Deletes a named custom TagLookupRules preset from QSettings."""
    presets = load_custom_rule_presets(settings)
    if settings is None or name not in presets:
        return presets
    presets.pop(name, None)
    settings.setValue("tag_lookup_custom_presets", json.dumps(presets, ensure_ascii=False))
    settings.sync()
    return presets


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class LookupCandidate:
    source: str  # "MusicBrainz", "iTunes", "Deezer", "Gemini (Google Search)", "Hybrid (...)"
    score: float = 0.0
    title: str = ""
    artists: list[str] = field(default_factory=list)
    featured_artists: list[str] = field(default_factory=list)
    album_artist: str = ""
    album_artists: list[str] = field(default_factory=list)
    album: str = ""
    composers: list[str] = field(default_factory=list)
    album_composers: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    original_date: str = ""
    release_date: str = ""
    edition_note: str = ""
    is_remaster: bool = False
    is_soundtrack: bool = False
    is_multi_composer_ost: Optional[bool] = None
    soundtrack_kind: str = ""  # "film", "drama", "game", "anime", ""
    track_num: Optional[int] = None
    track_total: Optional[int] = None
    disc_num: Optional[int] = None
    disc_total: Optional[int] = None
    duration: int = 0  # seconds
    cover_url: str = ""
    notes: str = ""
    mb_recording_id: str = ""
    mb_release_id: str = ""
    mb_release_group_id: str = ""


@dataclass
class TrackLookupResult:
    track: Track
    query: str
    candidates: list[LookupCandidate] = field(default_factory=list)
    selected_idx: int = 0
    error: str = ""
    used_deep_fallback: bool = False

    def active_candidate(self) -> Optional[LookupCandidate]:
        if 0 <= self.selected_idx < len(self.candidates):
            return self.candidates[self.selected_idx]
        return None


# ---------------------------------------------------------------------------
# Text / Normalization Helpers
# ---------------------------------------------------------------------------


def _fold_text(text: str) -> str:
    if not text:
        return ""
    norm = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in norm if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", stripped.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _text_similarity(a: str, b: str) -> float:
    fa, fb = _fold_text(a), _fold_text(b)
    if not fa or not fb:
        return 0.0
    if fa == fb:
        return 1.0
    if fa in fb or fb in fa:
        shorter, longer = (fa, fb) if len(fa) <= len(fb) else (fb, fa)
        return max(0.82, len(shorter) / max(1, len(longer)))
    return difflib.SequenceMatcher(None, fa, fb).ratio()


def _dedup_preserve(items: Sequence[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = re.sub(r"\s+", " ", str(raw or "")).strip()
        if not s:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _natural_join(names: Sequence[str]) -> str:
    clean = _dedup_preserve(names)
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} & {clean[1]}"
    return f"{', '.join(clean[:-1])} & {clean[-1]}"


def _split_artist_string(raw: str) -> list[str]:
    """Splits a messy multi-artist string into clean individual names while protecting band names & Jr./Sr."""
    text = re.sub(r"\s+", " ", (raw or "")).strip()
    if not text:
        return []
    if text.lower() in _PROTECTED_LOWER_MAP:
        return [_PROTECTED_LOWER_MAP[text.lower()]]

    # Mask protected names and Jr./Sr. suffixes with placeholders before splitting
    placeholders: dict[str, str] = {}
    masked = text
    idx = 0

    for name in sorted(PROTECTED_ARTISTS, key=len, reverse=True):
        pat = re.compile(re.escape(name), re.IGNORECASE)
        if pat.search(masked):
            token = f"__PROT{idx}__"
            idx += 1
            placeholders[token] = name
            masked = pat.sub(token, masked)

    # Protect ", Jr." / ", Sr." / ", III" suffixes
    def _mask_suffix(m: re.Match) -> str:
        nonlocal idx
        token = f"__PROT{idx}__"
        idx += 1
        placeholders[token] = m.group(0)
        return token

    masked = re.sub(r",\s*(?:Jr\.?|Sr\.?|II|III|IV)\b", _mask_suffix, masked)

    # Split on ';', ' feat. ', ' ft. ', ' featuring ', ' x ', ' × ', ' & ', ' / ', ','
    # Note: do NOT split on ' & The ' or ' + The ' (band names)
    masked = re.sub(r"\s+([&+])\s+(The\b)", lambda m: f" __BANDSEP_{'AMP' if m.group(1) == '&' else 'PLUS'}__ {m.group(2)}", masked, flags=re.IGNORECASE)
    parts = re.split(
        r"\s*(?:;|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b|×|\s+x\s+|\s+&\s+|\s+/\s+|,)\s*",
        masked,
        flags=re.IGNORECASE,
    )

    out: list[str] = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        p = p.replace("__BANDSEP_AMP__", "&").replace("__BANDSEP_PLUS__", "+")
        for tok, orig in placeholders.items():
            p = p.replace(tok, orig)
        p = re.sub(r"\s+", " ", p).strip(" ,;-")
        if p:
            out.append(p)
    return _dedup_preserve(out)


def _clean_title(title: str, clean_noise: bool = True) -> tuple[str, list[str]]:
    """Returns (cleaned_title, extracted_featured_artists)."""
    t = re.sub(r"\s+", " ", (title or "")).strip()
    if not t:
        return "", []
    if clean_noise:
        t = _LEADING_TRACK_NUM_RE.sub("", t)
        t = _NOISY_TITLE_BRACKETS_RE.sub("", t)
        t = _NOISY_BITRATE_WORD_RE.sub("", t)
        t = re.sub(r"\s+", " ", t).strip(" -_")

    feats: list[str] = []
    for m in _FEAT_PAREN_RE.finditer(t):
        feats.extend(_split_artist_string(m.group(1)))
    t_no_feat = _FEAT_PAREN_RE.sub("", t)
    m_inline = _FEAT_INLINE_RE.search(t_no_feat)
    if m_inline:
        feats.extend(_split_artist_string(m_inline.group(1)))
        t_no_feat = t_no_feat[: m_inline.start()]

    t_no_feat = re.sub(r"\s+", " ", t_no_feat).strip(" -")
    return t_no_feat, _dedup_preserve(feats)


def normalize_date_string(raw: str, year_only: bool = False) -> str:
    """Normalizes a date to strict YYYY-MM-DD or YYYY, rejecting invalid placeholders like YYYY-00-00."""
    s = (raw or "").strip()
    if not s:
        return ""
    # ISO timestamp e.g. 2013-04-26T07:00:00Z
    m_iso = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", s)
    if m_iso:
        year_s, mon_s, day_s = m_iso.group(1), m_iso.group(2), m_iso.group(3)
        year = int(year_s)
        if not (1800 <= year <= 2100):
            return ""
        if year_only:
            return year_s
        if mon_s and day_s:
            mon, day = int(mon_s), int(day_s)
            if 1 <= mon <= 12 and 1 <= day <= 31:
                return f"{year_s}-{mon_s}-{day_s}"
        return year_s

    # Fallback: extract any valid 4-digit year
    m_yr = re.search(r"\b(1[89]\d{2}|20\d{2})\b", s)
    return m_yr.group(1) if m_yr else ""


def _normalize_languages(langs: Sequence[str], bengali_name: str = "Bangla") -> list[str]:
    out: list[str] = []
    for raw in langs:
        for tok in re.split(r"[;,/]+", str(raw or "")):
            s = tok.strip()
            if not s:
                continue
            mapped = _LANGUAGE_MAP.get(s.lower())
            if mapped is None:
                mapped = s.title() if s.islower() else s
            if mapped == "Bangla" and bengali_name == "Bengali":
                mapped = "Bengali"
            elif mapped == "Bengali" and bengali_name == "Bangla":
                mapped = "Bangla"
            if mapped:
                out.append(mapped)
    return _dedup_preserve(out)


def _normalize_genres(
    genres: Sequence[str],
    is_soundtrack: bool,
    soundtrack_kind: str,
    languages: Sequence[str],
    soundtrack_subgenre: bool,
) -> list[str]:
    out: list[str] = []
    for raw in genres:
        for tok in re.split(r"[;,]+", str(raw or "")):
            s = re.sub(r"\s+", " ", tok).strip()
            if not s:
                continue
            canon = _GENRE_CANONICAL.get(s.lower())
            if canon is None:
                # Skip overly verbose 5+ word MusicBrainz folksonomy tags
                if len(s.split()) >= 5:
                    continue
                canon = s.title() if s.islower() else s
            out.append(canon)

    if is_soundtrack and not any(g.lower() == "soundtrack" for g in out):
        out.insert(0, "Soundtrack")

    out = _dedup_preserve(out)

    if is_soundtrack and soundtrack_subgenre:
        sub = ""
        kind_l = (soundtrack_kind or "").lower()
        langs_l = {x.lower() for x in languages}
        if kind_l == "anime":
            sub = "Anime"
        elif kind_l == "game":
            sub = "Game"
        elif kind_l in {"k-drama", "kdrama"} or ("korean" in langs_l and kind_l == "drama"):
            sub = "K-Drama"
        elif "hindi" in langs_l:
            sub = "Bollywood"
        elif "bangla" in langs_l or "bengali" in langs_l:
            sub = "Bangla"
        elif "tamil" in langs_l:
            sub = "Tamil"
        if sub and not any(g.lower() == sub.lower() for g in out):
            # Insert right after Soundtrack
            try:
                st_idx = [g.lower() for g in out].index("soundtrack")
                out.insert(st_idx + 1, sub)
            except ValueError:
                out.insert(0, sub)
    elif is_soundtrack and not soundtrack_subgenre:
        # Keep Soundtrack clean without extra Bollywood/Bangla sub-genre if disabled
        out = [g for g in out if g.lower() not in {"bollywood"}]

    return _dedup_preserve(out)[:3]


def normalize_candidate_for_riffle(
    cand: LookupCandidate,
    rules: TagLookupRules,
    current_track: Optional[Track] = None,
) -> dict[str, str]:
    """Deterministically formats a LookupCandidate into Riffle's 10 standard tag fields per `rules`."""
    # 1. Title & Featured Artists
    clean_title, title_feats = _clean_title(cand.title, clean_noise=rules.clean_title_noise)

    # 2. Artists (performers) & Featured Artists (lossless across Style 1 <-> Style 2 switches)
    raw_artists: list[str] = []
    for a in cand.artists:
        raw_artists.extend(_split_artist_string(a))
    raw_artists = _dedup_preserve(raw_artists)

    raw_feats: list[str] = []
    for f in cand.featured_artists:
        raw_feats.extend(_split_artist_string(f))
    all_feats = _dedup_preserve([*raw_feats, *title_feats])

    composers: list[str] = []
    for c in cand.composers:
        composers.extend(_split_artist_string(c))
    composers = _dedup_preserve(composers)

    if rules.feat_style == "title":
        # Style 2: keep (feat. ...) in Title; keep main artists without duplicating guests
        feat_lower = {f.lower() for f in all_feats}
        main_artists = [a for a in raw_artists if a.lower() not in feat_lower] or raw_artists
        if all_feats:
            final_title = f"{clean_title} (feat. {_natural_join(all_feats)})" if clean_title else ""
        else:
            final_title = clean_title
        final_artists = list(main_artists)
    else:
        # Style 1 (default): move feat. into Artist, keep Title clean
        final_title = clean_title
        final_artists = _dedup_preserve([*raw_artists, *all_feats])

    # Languages & Genres (needed before Composer-in-Artist instrumental check)
    languages = _normalize_languages(cand.languages, bengali_name=rules.bengali_name)
    is_ost = bool(
        cand.is_soundtrack
        or _SOUNDTRACK_HINT_RE.search(cand.album or "")
        or any(_SOUNDTRACK_HINT_RE.search(g or "") for g in cand.genres)
    )
    genres = _normalize_genres(
        cand.genres,
        is_soundtrack=is_ost,
        soundtrack_kind=cand.soundtrack_kind,
        languages=languages,
        soundtrack_subgenre=rules.soundtrack_subgenre,
    )

    # Composer-in-Artist rule
    if composers:
        is_inst_or_classical = any(
            x.lower() in {"instrumental", "classical"}
            for x in (*languages, *genres)
        )
        if rules.composer_in_artist == "always" or (
            rules.composer_in_artist == "instrumental" and is_inst_or_classical
        ):
            final_artists = _dedup_preserve([*final_artists, *composers])

    # 3. Album Artist
    source_aa = re.sub(r"\s+", " ", (cand.album_artist or "")).strip()
    raw_aa_list: list[str] = []
    for aa in cand.album_artists:
        raw_aa_list.extend(_split_artist_string(aa))
    source_aa_parts = _dedup_preserve(raw_aa_list) or (_split_artist_string(source_aa) if source_aa else [])
    if len(source_aa_parts) == 1 and source_aa_parts[0].lower() == "various artists" and raw_aa_list:
        source_aa_parts = _dedup_preserve(raw_aa_list)

    def _format_joint_aa(names: Sequence[str]) -> str:
        clean = _dedup_preserve(names)
        if not clean:
            return ""
        if len(clean) == 1:
            return clean[0]
        if len(clean) <= 3:
            if rules.joint_album_artist == "semicolon":
                return "; ".join(clean)
            if rules.joint_album_artist == "various_artists":
                return "Various Artists"
            return _natural_join(clean)
        return "Various Artists"

    album_composers: list[str] = []
    for c in cand.album_composers:
        album_composers.extend(_split_artist_string(c))
    album_composers = _dedup_preserve(album_composers)

    if is_ost:
        ost_composers = album_composers or composers
        if cand.is_multi_composer_ost is not None:
            is_multi_ost = bool(cand.is_multi_composer_ost)
        else:
            is_multi_ost = bool(len(album_composers) > 1 or len(composers) > 1)
        if is_multi_ost:
            if rules.ost_multi_album_artist == "various_artists":
                final_aa = "Various Artists"
            elif rules.ost_multi_album_artist == "joint_3":
                final_aa = _natural_join(ost_composers) if 2 <= len(ost_composers) <= 3 else "Various Artists"
            elif rules.ost_multi_album_artist == "semicolon":
                final_aa = "; ".join(ost_composers) if len(ost_composers) >= 2 else (source_aa or "Various Artists")
            elif rules.ost_multi_album_artist == "primary_composer":
                final_aa = ost_composers[0] if ost_composers else (source_aa or "Various Artists")
            else:
                final_aa = source_aa or "Various Artists"
        elif len(ost_composers) >= 1:
            if rules.ost_single_album_artist == "composer":
                final_aa = (
                    ost_composers[0]
                    if len(ost_composers) == 1
                    else _format_joint_aa(ost_composers)
                )
            elif rules.ost_single_album_artist == "various_artists":
                final_aa = "Various Artists"
            elif rules.ost_single_album_artist == "lead_artist":
                final_aa = final_artists[0] if final_artists else ost_composers[0]
            else:
                final_aa = source_aa or (
                    ost_composers[0]
                    if len(ost_composers) == 1
                    else _format_joint_aa(ost_composers)
                )
        else:
            # OST without known composer
            if source_aa_parts and source_aa_parts[0].lower() != "various artists":
                final_aa = _format_joint_aa(source_aa_parts)
            elif source_aa:
                final_aa = source_aa
            else:
                final_aa = "Various Artists"
    else:
        # Non-OST album: never copy guest feat. artists into Album Artist; preserve Various Artists compilations
        if source_aa_parts and len(source_aa_parts) == 1 and source_aa_parts[0].lower() == "various artists":
            final_aa = "Various Artists"
        elif source_aa_parts:
            final_aa = _format_joint_aa(source_aa_parts)
        elif final_artists:
            feat_lower = {f.lower() for f in all_feats}
            non_feat = [a for a in raw_artists if a.lower() not in feat_lower] or final_artists
            final_aa = _format_joint_aa(non_feat) if len(non_feat) > 1 else non_feat[0]
        else:
            final_aa = source_aa

    # 4. Album
    final_album = re.sub(r"\s+", " ", (cand.album or "")).strip()
    if rules.clean_verbose_album_suffixes and final_album:
        final_album = _VERBOSE_ALBUM_SUFFIX_RE.sub("", final_album).strip()

    # 5. Year / Date
    year_only = rules.date_format == "year_only"
    orig_d = normalize_date_string(cand.original_date, year_only=year_only)
    rel_d = normalize_date_string(cand.release_date, year_only=year_only)
    if rules.date_source == "keep_existing" and current_track is not None:
        existing_raw = current_track.raw_date or (str(current_track.year) if current_track.year else "")
        existing_norm = normalize_date_string(existing_raw, year_only=year_only)
        final_date = existing_norm or orig_d or rel_d
    elif rules.date_source == "remaster":
        final_date = rel_d or orig_d
    else:
        final_date = orig_d or rel_d

    # 6. Track # & Disc #
    def _existing_pair_str(num: Optional[int], tot: Optional[int]) -> str:
        if num is None or num <= 0:
            return ""
        return f"{num}/{tot}" if (tot and tot >= num) else str(num)

    if rules.track_disc_format == "keep_existing" and current_track is not None and current_track.track_num:
        final_track_num = _existing_pair_str(current_track.track_num, current_track.track_total)
    elif cand.track_num is not None and cand.track_num > 0:
        if rules.track_disc_format == "number_only":
            final_track_num = str(cand.track_num)
        else:
            eff_total = cand.track_total if (cand.track_total and cand.track_total >= cand.track_num) else None
            if (
                eff_total is None
                and current_track is not None
                and current_track.track_total
                and current_track.track_total >= cand.track_num
                and (current_track.track_num is None or current_track.track_num == cand.track_num)
            ):
                eff_total = current_track.track_total
            final_track_num = f"{cand.track_num}/{eff_total}" if eff_total else str(cand.track_num)
    else:
        final_track_num = ""

    if rules.track_disc_format == "keep_existing" and current_track is not None and current_track.disc_num:
        final_disc_num = _existing_pair_str(current_track.disc_num, current_track.disc_total)
    elif cand.disc_num is not None and cand.disc_num > 0:
        eff_dtot = cand.disc_total if (cand.disc_total and cand.disc_total >= cand.disc_num) else None
        if (
            eff_dtot is None
            and current_track is not None
            and current_track.disc_total
            and current_track.disc_total >= cand.disc_num
            and (current_track.disc_num is None or current_track.disc_num == cand.disc_num)
        ):
            eff_dtot = current_track.disc_total
        is_single_disc = cand.disc_num == 1 and (eff_dtot is None or eff_dtot == 1)
        if (
            is_single_disc
            and rules.single_disc_mode == "multi_only"
            and (current_track is None or current_track.disc_num is None)
        ):
            final_disc_num = ""
        elif rules.track_disc_format == "number_only":
            final_disc_num = str(cand.disc_num)
        else:
            if eff_dtot is None and is_single_disc and rules.single_disc_mode == "always":
                eff_dtot = 1
            final_disc_num = f"{cand.disc_num}/{eff_dtot}" if eff_dtot else str(cand.disc_num)
    else:
        final_disc_num = ""

    return {
        "title": final_title,
        "artist": "; ".join(final_artists),
        "album_artist": final_aa,
        "album": final_album,
        "date": final_date,
        "genre": "; ".join(genres),
        "language": "; ".join(languages),
        "composer": "; ".join(composers),
        "track_num": final_track_num,
        "disc_num": final_disc_num,
    }


# ---------------------------------------------------------------------------
# Deep Query Builder (Messy Filenames & Missing Tags)
# ---------------------------------------------------------------------------


def parse_messy_filename(path: Path) -> tuple[str, str, str]:
    """Extracts (title_hint, artist_hint, album_hint) from a messy filename and its parent folders."""
    stem = _LEADING_TRACK_NUM_RE.sub("", path.stem)
    stem = stem.replace("_", " ")
    stem = _LEADING_TRACK_NUM_RE.sub("", stem)
    stem = re.sub(r"^\s*\d{1,3}\s+(?=[A-Za-z])", "", stem)
    stem = _NOISY_TITLE_BRACKETS_RE.sub("", stem)
    stem = _NOISY_BITRATE_WORD_RE.sub("", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" -._")

    album_hint = ""
    # Extract trailing "(Movie / Album)" if not a version qualifier
    m_paren = re.search(r"\s*\(([^()]{2,40})\)\s*$", stem)
    if m_paren:
        inner = m_paren.group(1).strip()
        if not re.search(r"\b(?:live|acoustic|remix|remaster|feat\.?|ft\.?|version|edit|mono|stereo)\b", inner, re.IGNORECASE):
            album_hint = inner
            stem = stem[: m_paren.start()].strip(" -")

    artist_hint = ""
    title_hint = stem
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", stem) if p.strip()]
    if len(parts) >= 3:
        # e.g. "Artist - Album - Title" or "01 - Artist - Title"
        if parts[0].isdigit():
            artist_hint, title_hint = parts[1], " - ".join(parts[2:])
        else:
            artist_hint, title_hint = parts[0], parts[-1]
            if not album_hint:
                album_hint = parts[1]
    elif len(parts) == 2:
        artist_hint, title_hint = parts[0], parts[1]

    # Inspect parent folder(s) for album/artist hints when still missing
    parent_name = path.parent.name.strip()
    grandparent_name = path.parent.parent.name.strip() if path.parent.parent else ""
    generic_dirs = {"music", "downloads", "download", "songs", "audio", "tracks", "new folder", "desktop", "tmp"}
    if not album_hint and parent_name and parent_name.lower() not in generic_dirs:
        cleaned_parent = re.sub(r"\s*[\(\[]\d{4}[\)\]]\s*", " ", parent_name).strip(" -_")
        if cleaned_parent:
            album_hint = cleaned_parent
    if not artist_hint and grandparent_name and grandparent_name.lower() not in generic_dirs:
        artist_hint = grandparent_name

    return title_hint.strip(), artist_hint.strip(), album_hint.strip()


def build_track_query_hints(track: Track) -> tuple[str, str, str, bool]:
    """Returns (title_hint, artist_hint, album_hint, used_filename_fallback)."""
    raw_title = (track.title or "").strip()
    raw_artist = (track.artist or "").strip()
    raw_album = (track.album or "").strip()

    title_clean, _ = _clean_title(raw_title, clean_noise=True)
    bad_title = not title_clean or bool(_GENERIC_TITLE_RE.match(title_clean))
    bad_artist = not raw_artist or bool(_GENERIC_ARTIST_RE.match(raw_artist))

    if not bad_title and not bad_artist:
        return title_clean, raw_artist, raw_album, False

    fn_title, fn_artist, fn_album = parse_messy_filename(Path(track.abs_path))
    title_out = fn_title if bad_title else title_clean
    artist_out = fn_artist if bad_artist else raw_artist
    album_out = raw_album or fn_album
    return title_out, artist_out, album_out, True


# ---------------------------------------------------------------------------
# HTTP Helpers (Mockable for Offline Unit Tests)
# ---------------------------------------------------------------------------


def _http_get_json(url: str, headers: Optional[dict[str, str]] = None, timeout: float = 12.0) -> Any:
    hdrs = {"User-Agent": _HTTP_USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    headers: Optional[dict[str, str]] = None,
    timeout: float = 25.0,
) -> Any:
    hdrs = {
        "User-Agent": _HTTP_USER_AGENT,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if headers:
        hdrs.update(headers)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _http_get_bytes(url: str, timeout: float = 12.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _HTTP_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _mb_rate_limit():
    global _LAST_MB_CALL_TS
    with _MB_RATE_LOCK:
        now = time.monotonic()
        wait = 1.05 - (now - _LAST_MB_CALL_TS)
        if wait > 0:
            time.sleep(wait)
        _LAST_MB_CALL_TS = time.monotonic()


def fetch_cover_art_payload(cover_url: str) -> Optional[ArtworkPayload]:
    """Downloads and validates a cover art URL (bounded LRU cache in memory per URL)."""
    url = (cover_url or "").strip()
    if not url:
        return None
    with _COVER_ART_LOCK:
        cached = _COVER_ART_CACHE.get(url)
        if cached is not None:
            _COVER_ART_CACHE.move_to_end(url)
            return cached
    raw = _http_get_bytes(url, timeout=15.0)
    if not raw:
        return None
    payload = prepare_artwork_payload_from_bytes(raw, source_name="online cover")
    with _COVER_ART_LOCK:
        _COVER_ART_CACHE[url] = payload
        _COVER_ART_CACHE.move_to_end(url)
        while len(_COVER_ART_CACHE) > _COVER_ART_CACHE_MAX:
            _COVER_ART_CACHE.popitem(last=False)
    return payload


# ---------------------------------------------------------------------------
# Candidate Scoring
# ---------------------------------------------------------------------------


def score_candidate(
    cand: LookupCandidate,
    title_hint: str,
    artist_hint: str,
    album_hint: str = "",
    duration_sec: int = 0,
) -> float:
    t_sim = _text_similarity(title_hint, cand.title)
    cand_artist_str = " ".join(cand.artists) or cand.album_artist
    a_sim = _text_similarity(artist_hint, cand_artist_str) if artist_hint else 0.75
    alb_sim = _text_similarity(album_hint, cand.album) if (album_hint and cand.album) else 0.5

    score = (t_sim * 55.0) + (a_sim * 30.0) + (alb_sim * 10.0)
    if duration_sec > 0 and cand.duration > 0:
        diff = abs(duration_sec - cand.duration)
        if diff <= 3:
            score += 10.0
        elif diff <= 7:
            score += 5.0
        elif diff >= 30:
            score -= 10.0
    return round(max(0.0, min(100.0, score)), 1)


# ---------------------------------------------------------------------------
# Provider 1: MusicBrainz WS/2
# ---------------------------------------------------------------------------


def _parse_mb_artist_credit(credits: Any) -> list[str]:
    if not isinstance(credits, list):
        return []
    out: list[str] = []
    for entry in credits:
        if isinstance(entry, dict):
            name = entry.get("name") or (entry.get("artist") or {}).get("name") or ""
            if name:
                out.append(str(name).strip())
    return _dedup_preserve(out)


def search_musicbrainz(
    title: str,
    artist: str = "",
    album: str = "",
    duration_sec: int = 0,
    limit: int = 8,
    relaxed: bool = False,
) -> list[LookupCandidate]:
    parts: list[str] = []
    if relaxed:
        q_text = " ".join(x for x in (title, artist, album) if x).strip()
        if not q_text:
            return []
        query = q_text
    else:
        def _esc_lucene(val: str) -> str:
            return val.replace("\\", "\\\\").replace('"', '\\"')

        if title:
            parts.append(f'recording:"{_esc_lucene(title)}"')
        if artist:
            parts.append(f'artist:"{_esc_lucene(artist)}"')
        if album and not artist:
            parts.append(f'release:"{_esc_lucene(album)}"')
        query = " AND ".join(parts)
        if not query:
            return []

    params = urllib.parse.urlencode({"query": query, "fmt": "json", "limit": str(limit)})
    url = f"https://musicbrainz.org/ws/2/recording/?{params}"
    _mb_rate_limit()
    data = _http_get_json(url, headers={"User-Agent": _MB_USER_AGENT})
    return parse_musicbrainz_recordings(data, title, artist, album, duration_sec)


def parse_musicbrainz_recordings(
    data: dict[str, Any],
    title_hint: str = "",
    artist_hint: str = "",
    album_hint: str = "",
    duration_sec: int = 0,
) -> list[LookupCandidate]:
    recs = data.get("recordings") or []
    candidates: list[LookupCandidate] = []
    for rec in recs:
        if not isinstance(rec, dict):
            continue
        r_id = str(rec.get("id") or "").strip()
        r_title = str(rec.get("title") or "").strip()
        r_artists = _parse_mb_artist_credit(rec.get("artist-credit"))
        r_dur = int(round((rec.get("length") or 0) / 1000.0)) if rec.get("length") else 0
        r_tags = [
            str(t.get("name") or "").strip()
            for t in (rec.get("tags") or [])
            if isinstance(t, dict) and t.get("name")
        ]
        # Extract composers from relations if present
        r_composers: list[str] = []
        for rel in rec.get("relations") or []:
            if isinstance(rel, dict) and str(rel.get("type") or "").lower() == "composer":
                a_name = (rel.get("artist") or {}).get("name")
                if a_name:
                    r_composers.append(str(a_name))

        releases = rec.get("releases") or []
        best_rel: Optional[dict[str, Any]] = None
        best_rel_rank: tuple[float, int, int] = (-1.0, -1, -1)
        album_orig_dates: list[str] = []
        other_orig_dates: list[str] = []
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            rg = rel.get("release-group") or {}
            p_type = str(rg.get("primary-type") or "").strip().lower()
            s_types = {str(x).strip().lower() for x in (rg.get("secondary-types") or [])}
            is_album_rg = p_type == "album" and "compilation" not in s_types
            frd = str(rg.get("first-release-date") or "").strip()
            rd = str(rel.get("date") or "").strip()
            eff_d = frd or rd
            if eff_d:
                if is_album_rg:
                    album_orig_dates.append(eff_d)
                else:
                    other_orig_dates.append(eff_d)

            alb_sim = _text_similarity(album_hint, str(rel.get("title") or "")) if album_hint else 0.0
            # Prefer official Album releases over Single/EP/Compilation (unless album_hint strongly matches another)
            type_pri = 3 if is_album_rg else (2 if p_type == "album" else (1 if p_type == "ep" else 0))
            has_date = 1 if eff_d else 0
            rank = (round(alb_sim, 2) if alb_sim >= 0.75 else 0.0, type_pri, has_date)
            if best_rel is None or rank > best_rel_rank:
                best_rel = rel
                best_rel_rank = rank

        def _mb_date_sort_key(d: str) -> tuple[int, int, int, int]:
            m = re.match(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", d.strip())
            if not m:
                return (9999, 99, 99, 9)
            yr = int(m.group(1))
            mo = int(m.group(2)) if m.group(2) else 99
            dy = int(m.group(3)) if m.group(3) else 99
            # Prefer full YYYY-MM-DD (specificity=0) over YYYY-MM (1) over YYYY (2) within the same year
            spec = 0 if m.group(3) else (1 if m.group(2) else 2)
            return (yr, spec, mo, dy)

        earliest_orig = min((d for d in album_orig_dates if d), key=_mb_date_sort_key, default="") or min(
            (d for d in other_orig_dates if d), key=_mb_date_sort_key, default=""
        )
        rel_title = ""
        rel_date = ""
        rel_aa = ""
        rel_id = ""
        rg_id = ""
        trk_num = None
        trk_tot = None
        disc_num = None
        disc_tot = None
        is_ost = False
        is_remaster = False
        edition_note = ""
        langs: list[str] = []

        if best_rel is not None:
            rel_title = str(best_rel.get("title") or "").strip()
            rel_date = str(best_rel.get("date") or "").strip()
            rel_id = str(best_rel.get("id") or "")
            rg = best_rel.get("release-group") or {}
            rg_id = str(rg.get("id") or "")
            rg_frd = str(rg.get("first-release-date") or "").strip()
            if rg_frd and (not earliest_orig or _mb_date_sort_key(rg_frd) < _mb_date_sort_key(earliest_orig)):
                earliest_orig = rg_frd
            aa_list = _parse_mb_artist_credit(best_rel.get("artist-credit"))
            if aa_list:
                rel_aa = _natural_join(aa_list) if len(aa_list) <= 3 else "Various Artists"
            sec_types = [str(x).lower() for x in (rg.get("secondary-types") or [])]
            if "soundtrack" in sec_types or _SOUNDTRACK_HINT_RE.search(rel_title):
                is_ost = True
            disambig = str(best_rel.get("disambiguation") or rec.get("disambiguation") or "")
            if _REMASTER_HINT_RE.search(f"{rel_title} {disambig}"):
                is_remaster = True
                edition_note = disambig or "Remaster/Reissue"
            text_rep = best_rel.get("text-representation") or {}
            if text_rep.get("language"):
                langs.append(str(text_rep["language"]))

            media = best_rel.get("media") or []
            if media and isinstance(media[0], dict):
                m0 = media[0]
                if m0.get("position"):
                    try:
                        disc_num = int(m0["position"])
                    except (TypeError, ValueError):
                        pass
                disc_tot = len(media) if len(media) > 1 else None
                if m0.get("track-count"):
                    try:
                        trk_tot = int(m0["track-count"])
                    except (TypeError, ValueError):
                        pass
                tracks_m = m0.get("track") or []
                if tracks_m and isinstance(tracks_m[0], dict):
                    raw_num = tracks_m[0].get("number")
                    raw_pos = tracks_m[0].get("position")
                    for cand_n in (raw_num, raw_pos):
                        if cand_n is None or str(cand_n).strip() == "":
                            continue
                        try:
                            parsed_n = int(str(cand_n).strip())
                            if parsed_n > 0:
                                trk_num = parsed_n
                                break
                        except (TypeError, ValueError):
                            continue

        cover_url = f"https://coverartarchive.org/release/{rel_id}/front-500" if rel_id else ""
        cand = LookupCandidate(
            source="MusicBrainz",
            title=r_title,
            artists=r_artists,
            album_artist=rel_aa,
            album=rel_title,
            composers=r_composers,
            genres=r_tags[:4],
            languages=langs,
            original_date=earliest_orig or rel_date,
            release_date=rel_date or earliest_orig,
            edition_note=edition_note,
            is_remaster=is_remaster,
            is_soundtrack=is_ost,
            track_num=trk_num,
            track_total=trk_tot,
            disc_num=disc_num,
            disc_total=disc_tot,
            duration=r_dur,
            cover_url=cover_url,
            mb_recording_id=r_id,
            mb_release_id=rel_id,
            mb_release_group_id=rg_id,
        )
        cand.score = score_candidate(cand, title_hint, artist_hint, album_hint, duration_sec)
        candidates.append(cand)

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def enrich_musicbrainz_recording(cand: LookupCandidate) -> None:
    """Enriches a MusicBrainz candidate with recording/work composer relations and work languages."""
    mbid = (cand.mb_recording_id or "").strip()
    if not mbid:
        return
    url = (
        f"https://musicbrainz.org/ws/2/recording/{urllib.parse.quote(mbid, safe='')}"
        "?inc=artist-rels+work-rels+work-level-rels&fmt=json"
    )
    _mb_rate_limit()
    data = _http_get_json(url, headers={"User-Agent": _MB_USER_AGENT})
    if not isinstance(data, dict):
        return

    composers: list[str] = list(cand.composers)
    writers: list[str] = []
    work_langs: list[str] = []

    def _collect_rels(rels: Any):
        if not isinstance(rels, list):
            return
        for rel in rels:
            if not isinstance(rel, dict):
                continue
            rtype = str(rel.get("type") or "").lower()
            a_name = (rel.get("artist") or {}).get("name")
            if a_name:
                if rtype == "composer":
                    composers.append(str(a_name))
                elif rtype == "writer":
                    writers.append(str(a_name))
            work = rel.get("work")
            if isinstance(work, dict):
                w_langs = work.get("languages")
                if isinstance(w_langs, list):
                    for wl in w_langs:
                        if wl:
                            work_langs.append(str(wl))
                elif work.get("language"):
                    work_langs.append(str(work["language"]))
                _collect_rels(work.get("relations"))

    _collect_rels(data.get("relations"))
    final_composers = _dedup_preserve(composers) or _dedup_preserve(writers)
    if final_composers:
        cand.composers = final_composers
    final_langs = _dedup_preserve(work_langs)
    if final_langs:
        cand.languages = final_langs


# ---------------------------------------------------------------------------
# Provider 2: iTunes Search API
# ---------------------------------------------------------------------------


def search_itunes(
    title: str,
    artist: str = "",
    album: str = "",
    duration_sec: int = 0,
    limit: int = 8,
) -> list[LookupCandidate]:
    term = " ".join(x for x in (title, artist, album) if x).strip()
    if not term:
        return []
    params = urllib.parse.urlencode(
        {"term": term, "media": "music", "entity": "song", "limit": str(limit)}
    )
    url = f"https://itunes.apple.com/search?{params}"
    data = _http_get_json(url)
    return parse_itunes_results(data, title, artist, album, duration_sec)


def parse_itunes_results(
    data: dict[str, Any],
    title_hint: str = "",
    artist_hint: str = "",
    album_hint: str = "",
    duration_sec: int = 0,
) -> list[LookupCandidate]:
    results = data.get("results") or []
    candidates: list[LookupCandidate] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        t_name = str(item.get("trackName") or "").strip()
        if not t_name:
            continue
        a_name = str(item.get("artistName") or "").strip()
        aa_name = str(item.get("collectionArtistName") or "").strip()
        alb_name = str(item.get("collectionName") or "").strip()
        rel_date = str(item.get("releaseDate") or "").strip()
        genre = str(item.get("primaryGenreName") or "").strip()
        dur_ms = item.get("trackTimeMillis") or 0
        dur_s = int(round(dur_ms / 1000.0)) if dur_ms else 0

        art_url = str(item.get("artworkUrl100") or item.get("artworkUrl60") or "").strip()
        if art_url:
            art_url = re.sub(r"\d+x\d+bb\.", "1200x1200bb.", art_url)

        is_ost = bool(_SOUNDTRACK_HINT_RE.search(f"{alb_name} {genre}"))
        is_rem = bool(_REMASTER_HINT_RE.search(f"{t_name} {alb_name}"))

        cand = LookupCandidate(
            source="iTunes",
            title=t_name,
            artists=_split_artist_string(a_name),
            album_artist=aa_name,
            album=alb_name,
            genres=[genre] if genre else [],
            original_date=rel_date,
            release_date=rel_date,
            is_remaster=is_rem,
            is_soundtrack=is_ost,
            track_num=item.get("trackNumber") or None,
            track_total=item.get("trackCount") or None,
            disc_num=item.get("discNumber") or None,
            disc_total=item.get("discCount") or None,
            duration=dur_s,
            cover_url=art_url,
        )
        cand.score = score_candidate(cand, title_hint, artist_hint, album_hint, duration_sec)
        candidates.append(cand)

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


# ---------------------------------------------------------------------------
# Provider 3: Deezer Search API
# ---------------------------------------------------------------------------


def search_deezer(
    title: str,
    artist: str = "",
    album: str = "",
    duration_sec: int = 0,
    limit: int = 8,
) -> list[LookupCandidate]:
    q = " ".join(x for x in (title, artist) if x).strip()
    if not q:
        return []
    params = urllib.parse.urlencode({"q": q, "limit": str(limit)})
    url = f"https://api.deezer.com/search?{params}"
    data = _http_get_json(url)
    return parse_deezer_results(data, title, artist, album, duration_sec)


def parse_deezer_results(
    data: dict[str, Any],
    title_hint: str = "",
    artist_hint: str = "",
    album_hint: str = "",
    duration_sec: int = 0,
) -> list[LookupCandidate]:
    items = data.get("data") or []
    candidates: list[LookupCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        t_name = str(item.get("title") or "").strip()
        if not t_name:
            continue
        contributors = item.get("contributors") or []
        artists = [
            str(c.get("name") or "").strip()
            for c in contributors
            if isinstance(c, dict) and c.get("name")
        ]
        if not artists:
            a_obj = item.get("artist") or {}
            if a_obj.get("name"):
                artists = _split_artist_string(str(a_obj["name"]))
        alb_obj = item.get("album") or {}
        alb_name = str(alb_obj.get("title") or "").strip()
        cover_url = str(
            alb_obj.get("cover_xl")
            or alb_obj.get("cover_big")
            or alb_obj.get("cover_medium")
            or ""
        ).strip()
        rel_date = str(item.get("release_date") or alb_obj.get("release_date") or "").strip()
        dur_s = int(item.get("duration") or 0)

        cand = LookupCandidate(
            source="Deezer",
            title=t_name,
            artists=artists,
            album=alb_name,
            original_date=rel_date,
            release_date=rel_date,
            is_remaster=bool(_REMASTER_HINT_RE.search(f"{t_name} {alb_name}")),
            is_soundtrack=bool(_SOUNDTRACK_HINT_RE.search(alb_name)),
            track_num=item.get("track_position") or None,
            disc_num=item.get("disk_number") or None,
            duration=dur_s,
            cover_url=cover_url,
        )
        cand.score = score_candidate(cand, title_hint, artist_hint, album_hint, duration_sec)
        candidates.append(cand)

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


# ---------------------------------------------------------------------------
# Provider 4: Gemini API with Google Search Grounding (First-Class Engine)
# ---------------------------------------------------------------------------


def _extract_json_from_gemini_text(text: str) -> Any:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Gemini returned an empty response.")
    # Strip markdown code fences if present
    m_fence = re.search(r"```(?:json)?\s*(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    if m_fence:
        raw = m_fence.group(1).strip()
    # Try direct parse first
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    # Locate candidate JSON objects/arrays and decode cleanly (ignoring prose/citations like [1])
    decoder = json.JSONDecoder()
    fallback_obj: Any = None
    last_exc: Optional[Exception] = None
    pos = 0
    found_any_brace = False
    while pos < len(raw):
        next_obj = raw.find("{", pos)
        next_arr = raw.find("[", pos)
        starts = [i for i in (next_obj, next_arr) if i >= 0]
        if not starts:
            break
        start = min(starts)
        found_any_brace = True
        try:
            obj, end_idx = decoder.raw_decode(raw, start)
            if isinstance(obj, dict) or (
                isinstance(obj, list) and any(isinstance(x, dict) for x in obj)
            ):
                return obj
            if fallback_obj is None and isinstance(obj, list):
                fallback_obj = obj
            pos = max(end_idx, start + 1)
        except json.JSONDecodeError as exc:
            last_exc = exc
            pos = start + 1
    if fallback_obj is not None:
        return fallback_obj
    if not found_any_brace:
        raise ValueError("Gemini response did not contain valid JSON.")
    raise ValueError(f"Invalid JSON in Gemini response: {last_exc}") from last_exc


def _build_gemini_generation_config(
    model: str,
    use_search: bool,
    max_output_tokens: int = 1024,
    include_thinking_cfg: bool = True,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "temperature": 0.1,
        "maxOutputTokens": max_output_tokens,
    }
    if not use_search:
        cfg["responseMimeType"] = "application/json"
    if include_thinking_cfg:
        low = model.lower()
        if "2.5-flash" in low:
            cfg["thinkingConfig"] = {"thinkingBudget": 0}
        elif "gemini-3" in low and "pro" not in low:
            cfg["thinkingConfig"] = {"thinkingLevel": "low"}
    return cfg


def _parse_retry_delay_seconds(err_msg: str) -> Optional[float]:
    m = re.search(r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*s", err_msg, re.IGNORECASE)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


def _is_zero_quota_error(err_msg: str) -> bool:
    low = err_msg.lower()
    return "limit: 0" in low or "quota exceeded" in low and ("per day" in low or "limit: 0" in low)


def _call_gemini_single_attempt(
    prompt: str,
    api_key: str,
    model: str,
    use_search: bool,
    timeout: float,
    max_output_tokens: int,
    include_thinking_cfg: bool = True,
) -> tuple[str, list[str]]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model, safe='')}:generateContent"
    )
    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": _build_gemini_generation_config(
            model,
            use_search=use_search,
            max_output_tokens=max_output_tokens,
            include_thinking_cfg=include_thinking_cfg,
        ),
    }
    if use_search:
        body["tools"] = [{"google_search": {}}]

    resp = _http_post_json(url, body, headers={"x-goog-api-key": api_key}, timeout=timeout)
    cands = resp.get("candidates") or []
    if not cands:
        raise RuntimeError("Gemini returned no candidates.")
    parts = (cands[0].get("content") or {}).get("parts") or []
    answer_parts = [
        str(p.get("text") or "")
        for p in parts
        if isinstance(p, dict) and not p.get("thought")
    ]
    text = "\n".join(answer_parts).strip()
    if not text:
        text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()

    sources: list[str] = []
    gm = cands[0].get("groundingMetadata") or {}
    for chunk in gm.get("groundingChunks") or []:
        if isinstance(chunk, dict):
            web = chunk.get("web") or {}
            if web.get("title"):
                sources.append(str(web["title"]))
    return text, _dedup_preserve(sources)[:4]


def _extract_http_error_msg(exc: urllib.error.HTTPError) -> str:
    err_body = ""
    try:
        err_body = exc.read().decode("utf-8", errors="replace")
        err_json = json.loads(err_body)
        return str(err_json.get("error", {}).get("message") or err_body)
    except Exception:
        return err_body or str(exc)
    finally:
        try:
            exc.close()
        except Exception:
            pass


def _sleep_cancellable(seconds: float, cancel_check: Optional[Callable[[], bool]] = None) -> None:
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        if cancel_check and cancel_check():
            raise RuntimeError("Lookup cancelled.")
        time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))


def _call_gemini_api(
    prompt: str,
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
    use_search: bool = True,
    timeout: float = 25.0,
    max_output_tokens: int = 1024,
    allow_fallback: bool = True,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> tuple[str, list[str]]:
    """Robust Gemini caller with fast thinking-budget control, 429 retry, grounding fallback, and model fallback."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Gemini API key is not configured. Open Tagging Rules -> Gemini to add one.")
    primary_model = (model or DEFAULT_GEMINI_MODEL).strip()
    models_to_try = [primary_model]
    if allow_fallback:
        for fb in _GEMINI_FALLBACK_MODELS:
            if fb.lower() != primary_model.lower():
                models_to_try.append(fb)

    last_err = ""
    for mdl in models_to_try:
        if cancel_check and cancel_check():
            raise RuntimeError("Lookup cancelled.")
        search_modes = [True, False] if (use_search and allow_fallback) else [use_search]
        for try_search in search_modes:
            include_thinking = True
            for attempt in range(2):
                if cancel_check and cancel_check():
                    raise RuntimeError("Lookup cancelled.")
                try:
                    text, sources = _call_gemini_single_attempt(
                        prompt,
                        api_key=key,
                        model=mdl,
                        use_search=try_search,
                        timeout=timeout,
                        max_output_tokens=max_output_tokens,
                        include_thinking_cfg=include_thinking,
                    )
                    meta_notes: list[str] = list(sources)
                    if mdl != primary_model:
                        meta_notes.append(f"fallback:{mdl}")
                    if use_search and not try_search:
                        meta_notes.append("no-search-fallback")
                    return text, meta_notes
                except urllib.error.HTTPError as exc:
                    msg = _extract_http_error_msg(exc)
                    last_err = f"Gemini API error ({exc.code}, {mdl}): {msg}"
                    # 1. Model doesn't support thinkingConfig or responseMimeType -> retry without thinkingConfig
                    if exc.code == 400 and include_thinking and "thinking" in msg.lower():
                        include_thinking = False
                        continue
                    # 2. Grounding unsupported on this model -> break to try_search=False
                    if exc.code == 400 and try_search and ("search" in msg.lower() or "tool" in msg.lower()):
                        break
                    # 3. 429 Rate Limit / Quota Exhausted
                    if exc.code == 429:
                        delay = _parse_retry_delay_seconds(msg)
                        if (
                            attempt == 0
                            and delay is not None
                            and 0 < delay <= 12.0
                            and not _is_zero_quota_error(msg)
                        ):
                            _sleep_cancellable(delay + 0.3, cancel_check=cancel_check)
                            continue
                        # If grounding caused quota error, try without search first; otherwise try next model
                        break
                    # 4. 404 Model not found -> try next fallback model
                    if exc.code == 404:
                        break
                    # 5. Auth / permission / invalid API key errors won't be fixed by fallback models
                    if exc.code in {401, 403} or (exc.code == 400 and "api key" in msg.lower()):
                        raise RuntimeError(last_err) from exc
                    break
            else:
                continue
            # If 404, no point retrying same model without search
            if "error (404," in last_err:
                break

    hint = ""
    if "429" in last_err:
        hint = " (Tip: Free-tier API keys have tight quotas on preview/Pro models or Google Search Grounding. Try 'gemini-2.5-flash-lite' or disable Google Search Grounding in Tagging Rules.)"
    raise RuntimeError(f"{last_err or 'Gemini request failed.'}{hint}")


def list_gemini_models(api_key: str, timeout: float = 15.0) -> list[str]:
    """Fetches live generateContent-capable Gemini model IDs for the given API key."""
    key = (api_key or "").strip()
    if not key:
        raise ValueError("Enter a Gemini API key first to fetch live models.")
    url = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100"
    try:
        data = _http_get_json(url, headers={"x-goog-api-key": key}, timeout=timeout)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
            msg = json.loads(err_body).get("error", {}).get("message") or err_body
        except Exception:
            msg = err_body or str(exc)
        raise RuntimeError(f"Gemini API error ({exc.code}): {msg}") from exc

    skip_tokens = ("-tts", "-image", "-embedding", "embedding-", "-aqa", "imagen", "veo", "lyria")
    models: list[str] = []
    for entry in data.get("models") or []:
        if not isinstance(entry, dict):
            continue
        methods = entry.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = str(entry.get("name") or "").strip()
        if name.startswith("models/"):
            name = name[len("models/") :]
        low = name.lower()
        if not low.startswith("gemini-"):
            continue
        if any(tok in low for tok in skip_tokens):
            continue
        models.append(name)

    def _sort_key(m: str):
        # Put newer major/minor versions first, preferring flash variants at the top
        m_ver = re.search(r"gemini-(\d+)(?:\.(\d+))?", m.lower())
        maj = int(m_ver.group(1)) if m_ver else 0
        min_v = int(m_ver.group(2)) if (m_ver and m_ver.group(2)) else 0
        is_flash = 1 if "flash" in m.lower() else 0
        return (-maj, -min_v, -is_flash, m)

    return sorted(_dedup_preserve(models), key=_sort_key)


def test_gemini_connection(
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
    use_search: bool = False,
) -> tuple[bool, str]:
    """Tests Gemini API key, model, and optional Google Search Grounding cleanly with timing."""
    t0 = time.monotonic()
    try:
        text, meta = _call_gemini_api(
            'Reply with only the JSON object: {"ok": true}',
            api_key=api_key,
            model=model,
            use_search=use_search,
            timeout=15.0,
            max_output_tokens=64,
            allow_fallback=False,
        )
        dt = time.monotonic() - t0
        parsed = _extract_json_from_gemini_text(text)
        mode_s = "Google Search ON" if use_search else "Standard"
        if isinstance(parsed, dict) and parsed.get("ok"):
            return True, f"Connected to {model} in {dt:.1f}s ({mode_s})."
        return True, f"Connected to {model} in {dt:.1f}s."
    except Exception as exc:
        return False, str(exc)


def _gemini_dict_to_candidate(item: dict[str, Any], sources: Sequence[str] = ()) -> LookupCandidate:
    def _to_list(val: Any) -> list[str]:
        if isinstance(val, list):
            return [str(x).strip() for x in val if str(x or "").strip()]
        if isinstance(val, str) and val.strip():
            return _split_artist_string(val)
        return []

    def _to_int(val: Any) -> Optional[int]:
        try:
            n = int(val)
            return n if n > 0 else None
        except (TypeError, ValueError):
            return None

    conf = 85.0
    try:
        if item.get("confidence") is not None:
            c = float(item["confidence"])
            conf = c * 100.0 if 0.0 <= c <= 1.0 else max(0.0, min(100.0, c))
    except (TypeError, ValueError):
        pass

    note_parts = []
    if item.get("notes"):
        note_parts.append(str(item["notes"]).strip())
    if sources:
        note_parts.append(f"Sources: {', '.join(sources[:3])}")

    raw_multi_ost = item.get("is_multi_composer_ost")
    is_multi_ost: Optional[bool] = raw_multi_ost if isinstance(raw_multi_ost, bool) else None

    return LookupCandidate(
        source="Gemini (Google Search)",
        score=round(conf, 1),
        title=str(item.get("title") or "").strip(),
        artists=_to_list(item.get("artists") or item.get("artist")),
        featured_artists=_to_list(item.get("featured_artists")),
        album_artist=str(item.get("album_artist") or "").strip(),
        album_artists=_to_list(item.get("album_artists")),
        album=str(item.get("album") or "").strip(),
        composers=_to_list(item.get("composers") or item.get("composer")),
        album_composers=_to_list(item.get("album_composers")),
        genres=_to_list(item.get("genres") or item.get("genre")),
        languages=_to_list(item.get("languages") or item.get("language")),
        original_date=str(item.get("original_date") or "").strip(),
        release_date=str(item.get("release_date") or "").strip(),
        edition_note=str(item.get("edition_note") or "").strip(),
        is_remaster=bool(item.get("is_remaster")),
        is_soundtrack=bool(item.get("is_soundtrack")),
        is_multi_composer_ost=is_multi_ost,
        soundtrack_kind=str(item.get("soundtrack_kind") or "").strip(),
        track_num=_to_int(item.get("track_num")),
        track_total=_to_int(item.get("track_total")),
        disc_num=_to_int(item.get("disc_num")),
        disc_total=_to_int(item.get("disc_total")),
        notes=" · ".join(note_parts),
    )


def search_gemini_track(
    track: Track,
    rules: TagLookupRules,
    query_override: str = "",
    existing_hint: Optional[LookupCandidate] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> list[LookupCandidate]:
    """Uses Gemini (+ Google Search Grounding) with the user's active Tagging Rules."""
    dur_str = f"{track.duration // 60}:{track.duration % 60:02d}" if track.duration else "unknown"
    p = Path(track.abs_path)
    ctx_lines = [
        f"Filename: {p.name}",
        f"Parent Folder: {p.parent.name}",
        f"Duration: {dur_str}",
        f"Current Title: {track.title or '(empty)'}",
        f"Current Artist: {track.artist or '(empty)'}",
        f"Current Album: {track.album or '(empty)'}",
        f"Current Album Artist: {track.album_artist or '(empty)'}",
        f"Current Date: {track.raw_date or track.year or '(empty)'}",
    ]
    if query_override.strip():
        ctx_lines.append(f"User Search Query: {query_override.strip()}")
    if existing_hint is not None:
        ctx_lines.append(
            f"Database Hint ({existing_hint.source}): "
            f"Title={existing_hint.title}, Artists={existing_hint.artists}, Album={existing_hint.album}, Date={existing_hint.original_date or existing_hint.release_date}"
        )

    prompt = (
        "You are a precision music metadata librarian. Identify this audio track accurately using Google Search if needed.\n\n"
        + rules.to_gemini_instructions()
        + "\n\nTrack context:\n"
        + "\n".join(ctx_lines)
        + "\n\nReturn ONLY valid JSON (no markdown commentary) matching this exact schema:\n"
        "{\n"
        '  "title": "string",\n'
        '  "artists": ["main performer(s)"],\n'
        '  "featured_artists": ["guest/feat. artist(s) if any, else []"],\n'
        '  "album_artist": "string",\n'
        '  "album_artists": ["album-level artist(s)"],\n'
        '  "album": "string",\n'
        '  "composers": ["composer(s) of THIS track"],\n'
        '  "album_composers": ["all composers across the full soundtrack album if soundtrack, else []"],\n'
        '  "genres": ["string"],\n'
        '  "languages": ["string"],\n'
        '  "original_date": "YYYY-MM-DD or YYYY",\n'
        '  "release_date": "YYYY-MM-DD or YYYY (edition/remaster date if different, else same as original_date)",\n'
        '  "edition_note": "string (e.g. 2011 Remaster or empty)",\n'
        '  "is_remaster": false,\n'
        '  "is_soundtrack": false,\n'
        '  "is_multi_composer_ost": false,\n'
        '  "soundtrack_kind": "film | drama | game | anime | empty",\n'
        '  "track_num": null,\n'
        '  "track_total": null,\n'
        '  "disc_num": null,\n'
        '  "disc_total": null,\n'
        '  "confidence": 95,\n'
        '  "notes": "brief verification note"\n'
        "}"
    )

    text, sources = _call_gemini_api(
        prompt,
        api_key=rules.gemini_api_key,
        model=rules.gemini_model,
        use_search=rules.gemini_use_search,
        cancel_check=cancel_check,
    )
    parsed = _extract_json_from_gemini_text(text)
    if isinstance(parsed, dict):
        items = [parsed]
    elif isinstance(parsed, list):
        items = [x for x in parsed if isinstance(x, dict)]
    else:
        return []

    out = [_gemini_dict_to_candidate(item, sources=sources) for item in items]
    # Pair high-res cover art from iTunes ONLY when we don't already have a hint cover
    already_has_cover = bool(existing_hint and existing_hint.cover_url)
    for cand in out:
        if not cand.cover_url and not already_has_cover and cand.title:
            try:
                it_hits = search_itunes(
                    cand.title,
                    cand.artists[0] if cand.artists else "",
                    cand.album,
                    duration_sec=track.duration,
                    limit=3,
                )
                if it_hits and it_hits[0].cover_url and it_hits[0].score >= 60.0:
                    cand.cover_url = it_hits[0].cover_url
            except Exception:
                pass
    return out


def search_gemini_batch(
    tracks: Sequence[Track],
    rules: TagLookupRules,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, LookupCandidate]:
    """Batched Gemini track-by-track lookup (up to 8 tracks per call) to avoid free-tier RPM limits & cut latency."""
    if not tracks:
        return {}
    lines: list[str] = []
    for i, trk in enumerate(tracks, start=1):
        dur_str = f"{trk.duration // 60}:{trk.duration % 60:02d}" if trk.duration else "?"
        p = Path(trk.abs_path)
        lines.append(
            f"{i}. file={p.name} | folder={p.parent.name} | title={trk.title or '?'} | "
            f"artist={trk.artist or '?'} | album={trk.album or '?'} | dur={dur_str}"
        )

    prompt = (
        "You are a precision music metadata librarian. Identify each independent audio track below accurately.\n\n"
        + rules.to_gemini_instructions()
        + "\n\nTracks:\n"
        + "\n".join(lines)
        + "\n\nReturn ONLY a valid JSON array (1 object per track, matching `index` 1..N):\n"
        '[{"index": 1, "title": "", "artists": [""], "album_artist": "", "album": "", "composers": [""], "album_composers": [], '
        '"genres": [""], "languages": [""], "original_date": "YYYY-MM-DD", "release_date": "YYYY-MM-DD", '
        '"edition_note": "", "is_remaster": false, "is_soundtrack": false, "is_multi_composer_ost": false, "soundtrack_kind": "", '
        '"track_num": null, "track_total": null, "disc_num": null, "disc_total": null, "confidence": 95, "notes": ""}]'
    )

    text, sources = _call_gemini_api(
        prompt,
        api_key=rules.gemini_api_key,
        model=rules.gemini_model,
        use_search=rules.gemini_use_search,
        timeout=40.0,
        max_output_tokens=min(4096, max(1024, len(tracks) * 350)),
        cancel_check=cancel_check,
    )
    parsed = _extract_json_from_gemini_text(text)
    if isinstance(parsed, dict) and isinstance(parsed.get("tracks"), list):
        items = parsed["tracks"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        return {}

    out: dict[str, LookupCandidate] = {}
    cover_cache: dict[tuple[str, str], str] = {}
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        try:
            t_idx = int(idx) - 1 if idx is not None else pos
        except (TypeError, ValueError):
            t_idx = pos
        if 0 <= t_idx < len(tracks):
            trk = tracks[t_idx]
            cand = _gemini_dict_to_candidate(item, sources=sources)
            if (
                not cand.cover_url
                and rules.cover_art_policy != "never"
                and cand.title
                and not (cancel_check and cancel_check())
            ):
                primary_art = cand.artists[0] if cand.artists else cand.album_artist
                ck = ((cand.album or cand.title).strip().lower(), primary_art.strip().lower())
                if ck in cover_cache:
                    cand.cover_url = cover_cache[ck]
                else:
                    try:
                        it_hits = search_itunes(
                            cand.title,
                            primary_art,
                            cand.album,
                            duration_sec=trk.duration,
                            limit=3,
                        )
                        if it_hits and it_hits[0].cover_url and it_hits[0].score >= 60.0:
                            cand.cover_url = it_hits[0].cover_url
                    except Exception:
                        pass
                    cover_cache[ck] = cand.cover_url
            out[trk.abs_path] = cand
    return out


def search_gemini_album(
    tracks: Sequence[Track],
    rules: TagLookupRules,
    album_hint: str = "",
    artist_hint: str = "",
    cancel_check: Optional[Callable[[], bool]] = None,
) -> dict[str, LookupCandidate]:
    """Batched Gemini album lookup: identifies an entire album in 1 call for 100% consistency."""
    if not tracks:
        return {}
    lines: list[str] = []
    for i, trk in enumerate(tracks, start=1):
        dur_str = f"{trk.duration // 60}:{trk.duration % 60:02d}" if trk.duration else "?"
        lines.append(
            f"{i}. file={Path(trk.abs_path).name} | title={trk.title or '?'} | artist={trk.artist or '?'} | dur={dur_str}"
        )

    prompt = (
        "You are a precision music metadata librarian. These audio files belong to the SAME album/release. "
        "Identify the album and every track accurately using Google Search if needed so that Album, Album Artist, "
        "Original Release Date, Genre, and Track/Disc totals are 100% consistent across all tracks.\n\n"
        + rules.to_gemini_instructions()
        + f"\n\nAlbum hint: {album_hint or '(unknown)'}\nArtist hint: {artist_hint or '(unknown)'}\n\n"
        "Tracks:\n"
        + "\n".join(lines)
        + "\n\nReturn ONLY valid JSON: an array of objects in the EXACT same order (1 object per track, matching `index` 1..N):\n"
        '[{"index": 1, "title": "", "artists": [""], "album_artist": "", "album": "", "composers": [""], "album_composers": [], '
        '"genres": [""], "languages": [""], "original_date": "YYYY-MM-DD", "release_date": "YYYY-MM-DD", '
        '"edition_note": "", "is_remaster": false, "is_soundtrack": false, "is_multi_composer_ost": false, "soundtrack_kind": "", '
        '"track_num": 1, "track_total": 10, "disc_num": 1, "disc_total": 1, "confidence": 95, "notes": ""}]'
    )

    text, sources = _call_gemini_api(
        prompt,
        api_key=rules.gemini_api_key,
        model=rules.gemini_model,
        use_search=rules.gemini_use_search,
        timeout=45.0,
        max_output_tokens=min(8192, max(1024, len(tracks) * 400)),
        cancel_check=cancel_check,
    )
    parsed = _extract_json_from_gemini_text(text)
    if isinstance(parsed, dict) and isinstance(parsed.get("tracks"), list):
        items = parsed["tracks"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        return {}

    # Fetch shared album cover art once via iTunes
    shared_cover = ""
    if items and isinstance(items[0], dict):
        first_album = str(items[0].get("album") or album_hint or "").strip()
        first_aa = str(items[0].get("album_artist") or artist_hint or "").strip()
        if first_album:
            try:
                it_hits = search_itunes(first_album, first_aa, limit=3)
                if it_hits and it_hits[0].cover_url:
                    shared_cover = it_hits[0].cover_url
            except Exception:
                pass

    out: dict[str, LookupCandidate] = {}
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        try:
            t_idx = int(idx) - 1 if idx is not None else pos
        except (TypeError, ValueError):
            t_idx = pos
        if 0 <= t_idx < len(tracks):
            cand = _gemini_dict_to_candidate(item, sources=sources)
            if not cand.cover_url and shared_cover:
                cand.cover_url = shared_cover
            out[tracks[t_idx].abs_path] = cand
    return out


# ---------------------------------------------------------------------------
# Cross-Provider Merging & Orchestration
# ---------------------------------------------------------------------------


def _merge_candidates(primary: LookupCandidate, secondary: LookupCandidate, label: str) -> LookupCandidate:
    """Merges complementary fields (e.g. MusicBrainz original_date/composer + iTunes cover/track_total)."""
    return LookupCandidate(
        source=label,
        score=max(primary.score, secondary.score),
        title=primary.title or secondary.title,
        artists=primary.artists or secondary.artists,
        featured_artists=primary.featured_artists or secondary.featured_artists,
        album_artist=primary.album_artist or secondary.album_artist,
        album_artists=primary.album_artists or secondary.album_artists,
        album=primary.album or secondary.album,
        composers=primary.composers or secondary.composers,
        album_composers=primary.album_composers or secondary.album_composers,
        genres=primary.genres or secondary.genres,
        languages=primary.languages or secondary.languages,
        original_date=primary.original_date or secondary.original_date,
        release_date=primary.release_date or secondary.release_date,
        edition_note=primary.edition_note or secondary.edition_note,
        is_remaster=primary.is_remaster or secondary.is_remaster,
        is_soundtrack=primary.is_soundtrack or secondary.is_soundtrack,
        is_multi_composer_ost=(
            primary.is_multi_composer_ost
            if primary.is_multi_composer_ost is not None
            else secondary.is_multi_composer_ost
        ),
        soundtrack_kind=primary.soundtrack_kind or secondary.soundtrack_kind,
        track_num=primary.track_num or secondary.track_num,
        track_total=primary.track_total or secondary.track_total,
        disc_num=primary.disc_num or secondary.disc_num,
        disc_total=primary.disc_total or secondary.disc_total,
        duration=primary.duration or secondary.duration,
        cover_url=primary.cover_url or secondary.cover_url,
        notes=" · ".join(x for x in (primary.notes, secondary.notes) if x),
        mb_recording_id=primary.mb_recording_id or secondary.mb_recording_id,
        mb_release_id=primary.mb_release_id or secondary.mb_release_id,
        mb_release_group_id=primary.mb_release_group_id or secondary.mb_release_group_id,
    )


def lookup_single_track(
    track: Track,
    source: str,
    rules: TagLookupRules,
    query_override: str = "",
    force_deep: bool = False,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> TrackLookupResult:
    """Looks up metadata candidates for a single track with multi-pass deep fallback."""
    if source == "deep":
        source = "hybrid" if rules.gemini_api_key.strip() else "free_all"
        force_deep = True
    elif source == "deep_gemini":
        source = "gemini"
        force_deep = True

    if query_override.strip():
        title_hint = query_override.strip()
        artist_hint = ""
        album_hint = ""
        used_deep = False
    else:
        title_hint, artist_hint, album_hint, used_deep = build_track_query_hints(track)

    query_disp = " - ".join(x for x in (artist_hint, title_hint) if x) or Path(track.abs_path).stem
    errors: list[str] = []
    all_cands: list[LookupCandidate] = []

    def _run_free_dbs(t_h: str, a_h: str, alb_h: str, relaxed_mb: bool = False) -> list[LookupCandidate]:
        found: list[LookupCandidate] = []
        want_mb = source in {"free_all", "hybrid", "musicbrainz"}
        want_it = source in {"free_all", "hybrid", "itunes"}
        want_dz = source in {"free_all", "hybrid", "deezer"}

        tasks: list[tuple[str, Callable[[], list[LookupCandidate]]]] = []
        if want_it:
            tasks.append(("iTunes", lambda: search_itunes(t_h, a_h, alb_h, duration_sec=track.duration)))
        if want_dz:
            tasks.append(("Deezer", lambda: search_deezer(t_h, a_h, alb_h, duration_sec=track.duration)))
        if want_mb:
            tasks.append(
                (
                    "MusicBrainz",
                    lambda: search_musicbrainz(
                        t_h, a_h, alb_h, duration_sec=track.duration, relaxed=relaxed_mb
                    ),
                )
            )
        if len(tasks) <= 1:
            for name, fn in tasks:
                try:
                    found.extend(fn())
                except Exception as exc:
                    errors.append(f"{name}: {exc}")
            return found

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(tasks)) as pool:
            futs = {pool.submit(fn): name for name, fn in tasks}
            for fut, name in futs.items():
                try:
                    found.extend(fut.result())
                except Exception as exc:
                    errors.append(f"{name}: {exc}")
        return found

    if source == "gemini":
        try:
            all_cands.extend(
                search_gemini_track(
                    track, rules, query_override=query_override, cancel_check=cancel_check
                )
            )
        except Exception as exc:
            errors.append(str(exc))
    else:
        # Pass 1: primary query
        if not (cancel_check and cancel_check()):
            all_cands.extend(_run_free_dbs(title_hint, artist_hint, album_hint, relaxed_mb=False))
        best_score = max((c.score for c in all_cands), default=0.0)

        # Pass 2 / Deep Fallback: if low score or force_deep, try filename/folder hints + relaxed MB
        if not (cancel_check and cancel_check()) and (force_deep or best_score < 60.0) and not query_override.strip():
            fn_t, fn_a, fn_alb = parse_messy_filename(Path(track.abs_path))
            if fn_t and (fn_t != title_hint or fn_a != artist_hint or force_deep):
                used_deep = True
                all_cands.extend(_run_free_dbs(fn_t, fn_a, fn_alb, relaxed_mb=True))

        # Enrich top MusicBrainz match with work-level composers & languages when missing
        mb_best = next((c for c in sorted(all_cands, key=lambda x: x.score, reverse=True) if c.source == "MusicBrainz"), None)
        if (
            not (cancel_check and cancel_check())
            and mb_best is not None
            and mb_best.mb_recording_id
            and mb_best.score >= 65.0
            and (not mb_best.composers or not mb_best.languages)
        ):
            try:
                enrich_musicbrainz_recording(mb_best)
            except Exception:
                pass

        # Cross-provider merge: combine best MusicBrainz (orig date/composer/lang) with best iTunes/Deezer (cover/totals)
        it_dz_best = next(
            (c for c in sorted(all_cands, key=lambda x: x.score, reverse=True) if c.source in {"iTunes", "Deezer"}),
            None,
        )
        def _artists_compatible_for_merge(c1: LookupCandidate, c2: LookupCandidate) -> bool:
            a1 = " ".join(c1.artists) or c1.album_artist
            a2 = " ".join(c2.artists) or c2.album_artist
            if not a1.strip() or not a2.strip():
                return True
            # If either side uses non-Latin script (e.g. Japanese/Bengali vs Romanized), don't block merge
            if any(ord(ch) > 0x024F for ch in a1) or any(ord(ch) > 0x024F for ch in a2):
                return True
            if _text_similarity(a1, a2) >= 0.40:
                return True
            def _norm_tokens(s: str) -> set[str]:
                folded = "".join(
                    ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
                ).lower()
                return set(re.findall(r"[a-z0-9]{2,}", folded))

            return bool(_norm_tokens(a1) & _norm_tokens(a2))

        if (
            mb_best is not None
            and it_dz_best is not None
            and _text_similarity(mb_best.title, it_dz_best.title) >= 0.78
            and _artists_compatible_for_merge(mb_best, it_dz_best)
        ):
            merged = _merge_candidates(
                mb_best,
                it_dz_best,
                label=f"Merged (MusicBrainz + {it_dz_best.source})",
            )
            # Prefer iTunes/Deezer high-res cover over CAA 500px when available
            if it_dz_best.cover_url:
                merged.cover_url = it_dz_best.cover_url
            merged.score = min(100.0, round(max(mb_best.score, it_dz_best.score) + 2.0, 1))
            all_cands.insert(0, merged)

        # Hybrid Gemini Enhance: when API key is configured and top result is weak or missing composer/language
        if not (cancel_check and cancel_check()) and source == "hybrid" and rules.gemini_api_key.strip():
            all_cands.sort(key=lambda c: c.score, reverse=True)
            top = all_cands[0] if all_cands else None
            needs_gemini = (
                force_deep
                or top is None
                or top.score < float(rules.hybrid_fallback_threshold)
                or not top.composers
                or not top.languages
            )
            if needs_gemini:
                try:
                    gem_cands = search_gemini_track(
                        track,
                        rules,
                        query_override=query_override,
                        existing_hint=top,
                        cancel_check=cancel_check,
                    )
                    if gem_cands:
                        g0 = gem_cands[0]
                        if (
                            top is not None
                            and _text_similarity(g0.title, top.title) >= 0.70
                            and _artists_compatible_for_merge(g0, top)
                        ):
                            hybrid_cand = _merge_candidates(
                                g0,
                                top,
                                label=f"Hybrid (Gemini + {top.source})",
                            )
                            # Keep Free DB's cover art & track/disc totals if Gemini omitted them
                            if top.cover_url:
                                hybrid_cand.cover_url = top.cover_url
                            all_cands.insert(0, hybrid_cand)
                        else:
                            all_cands.insert(0, g0)
                except Exception as exc:
                    if not (cancel_check and cancel_check()):
                        errors.append(f"Gemini: {exc}")

    all_cands.sort(key=lambda c: c.score, reverse=True)
    return TrackLookupResult(
        track=track,
        query=query_disp,
        candidates=all_cands[:10],
        selected_idx=0,
        error="; ".join(errors) if (errors and not all_cands) else "",
        used_deep_fallback=used_deep,
    )


def lookup_album_tracks(
    tracks: Sequence[Track],
    source: str,
    rules: TagLookupRules,
    query_override: str = "",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> list[TrackLookupResult]:
    """Match-as-Album mode: fetches consistent album metadata for a group of tracks."""
    if not tracks:
        return []
    # Infer shared album & artist hints
    albums = [t.album.strip() for t in tracks if (t.album or "").strip()]
    artists = [t.album_artist.strip() or t.artist.strip() for t in tracks if (t.album_artist or t.artist or "").strip()]
    album_hint = query_override.strip() or (max(set(albums), key=albums.count) if albums else Path(tracks[0].abs_path).parent.name)
    artist_hint = max(set(artists), key=artists.count) if artists else ""

    # If Gemini is selected (or Hybrid with API key), use batched album lookup for 100% album consistency
    if source in {"gemini", "hybrid"} and rules.gemini_api_key.strip():
        if progress_cb:
            progress_cb(1, max(1, len(tracks)), f"Gemini album lookup: {album_hint}...")
        try:
            gem_map = search_gemini_album(
                tracks,
                rules,
                album_hint=album_hint,
                artist_hint=artist_hint,
                cancel_check=cancel_check,
            )
            if gem_map:
                results: list[TrackLookupResult] = []
                for idx, trk in enumerate(tracks, start=1):
                    if cancel_check and cancel_check():
                        break
                    if progress_cb:
                        progress_cb(idx, len(tracks), Path(trk.abs_path).name)
                    g_cand = gem_map.get(trk.abs_path)
                    results.append(
                        TrackLookupResult(
                            track=trk,
                            query=f"{artist_hint} - {album_hint}".strip(" -"),
                            candidates=[g_cand] if g_cand else [],
                            selected_idx=0,
                        )
                    )
                return results
        except Exception:
            if cancel_check and cancel_check():
                return []
            if source == "gemini":
                raise
            gemini_album_failed = True
        else:
            gemini_album_failed = False
    else:
        gemini_album_failed = False

    if cancel_check and cancel_check():
        return []

    # Free DB album lookup: search iTunes for album tracks first, fall back to track-by-track with shared album context
    it_album_tracks: list[LookupCandidate] = []
    if source in {"free_all", "hybrid", "itunes"} and album_hint:
        try:
            it_album_tracks = search_itunes(album_hint, artist_hint, limit=50)
        except Exception:
            it_album_tracks = []

    results: list[TrackLookupResult] = []
    for idx, trk in enumerate(tracks, start=1):
        if cancel_check and cancel_check():
            break
        if progress_cb:
            progress_cb(idx, len(tracks), Path(trk.abs_path).name)
        t_hint, a_hint, _, _ = build_track_query_hints(trk)
        matched_from_album: list[LookupCandidate] = []
        for c in it_album_tracks:
            s = score_candidate(c, t_hint, a_hint or artist_hint, album_hint, trk.duration)
            if s >= 55.0:
                cloned = LookupCandidate(**asdict(c))
                cloned.score = s
                matched_from_album.append(cloned)
        matched_from_album.sort(key=lambda x: x.score, reverse=True)
        if matched_from_album and matched_from_album[0].score >= 75.0:
            results.append(
                TrackLookupResult(
                    track=trk,
                    query=f"{artist_hint} - {album_hint}".strip(" -"),
                    candidates=matched_from_album[:8],
                    selected_idx=0,
                )
            )
        else:
            fallback_src = "free_all" if (source == "hybrid" and gemini_album_failed) else source
            res = lookup_single_track(trk, source=fallback_src, rules=rules, cancel_check=cancel_check)
            if matched_from_album:
                res.candidates = sorted(
                    [*res.candidates, *matched_from_album[:3]],
                    key=lambda x: x.score,
                    reverse=True,
                )[:10]
            results.append(res)
    return results


# ---------------------------------------------------------------------------
# Background QThread Worker
# ---------------------------------------------------------------------------


class TagLookupWorker(QThread):
    """Non-blocking, cancellable background worker for single/batch/album online tag lookup."""

    progress = pyqtSignal(int, int, str)  # done, total, status_text
    track_done = pyqtSignal(int, object)  # index, TrackLookupResult
    finished_all = pyqtSignal(list, str)  # list[TrackLookupResult], fatal_error

    def __init__(
        self,
        tracks: Sequence[Track],
        source: str,
        rules: TagLookupRules,
        mode: str = "track",  # "track" | "album"
        query_override: str = "",
        force_deep: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.tracks = list(tracks)
        self.source = source
        self.rules = rules
        self.mode = mode
        self.query_override = query_override
        self.force_deep = force_deep
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        results: list[TrackLookupResult] = []
        try:
            eff_force_deep = self.force_deep or self.source in {"deep", "deep_gemini"}
            if not eff_force_deep and self.mode == "album" and len(self.tracks) > 1:
                results = lookup_album_tracks(
                    self.tracks,
                    source=self.source,
                    rules=self.rules,
                    query_override=self.query_override,
                    progress_cb=lambda d, tot, msg: self.progress.emit(d, tot, msg),
                    cancel_check=lambda: self._cancelled,
                )
                for idx, res in enumerate(results):
                    self.track_done.emit(idx, res)
            elif (
                not eff_force_deep
                and self.source == "gemini"
                and len(self.tracks) > 1
                and not self.query_override.strip()
            ):
                # Batch independent tracks in chunks of 8 to save free-tier RPM/RPD quota & cut latency
                total = len(self.tracks)
                chunk_size = 8
                for start in range(0, total, chunk_size):
                    if self._cancelled:
                        break
                    chunk = self.tracks[start : start + chunk_size]
                    end_num = min(total, start + len(chunk))
                    self.progress.emit(start + 1, total, f"Gemini batch {start + 1}-{end_num} of {total}...")
                    chunk_err = ""
                    try:
                        gem_map = search_gemini_batch(
                            chunk, self.rules, cancel_check=lambda: self._cancelled
                        )
                    except Exception as exc:
                        if self._cancelled:
                            break
                        gem_map = {}
                        chunk_err = str(exc)
                    for offset, trk in enumerate(chunk):
                        idx = start + offset
                        cand = gem_map.get(trk.abs_path)
                        res = TrackLookupResult(
                            track=trk,
                            query=Path(trk.abs_path).stem,
                            candidates=[cand] if cand else [],
                            selected_idx=0,
                            error=chunk_err if not cand else "",
                        )
                        results.append(res)
                        self.track_done.emit(idx, res)
                    self.progress.emit(end_num, total, f"Completed {end_num}/{total}")
            else:
                total = len(self.tracks)
                for idx, trk in enumerate(self.tracks):
                    if self._cancelled:
                        break
                    self.progress.emit(idx + 1, total, Path(trk.abs_path).name)
                    q_ov = self.query_override if total == 1 else ""
                    res = lookup_single_track(
                        trk,
                        source=self.source,
                        rules=self.rules,
                        query_override=q_ov,
                        force_deep=eff_force_deep,
                        cancel_check=lambda: self._cancelled,
                    )
                    results.append(res)
                    self.track_done.emit(idx, res)
            self.finished_all.emit(results, "")
        except Exception as exc:
            if self._cancelled:
                self.finished_all.emit(results, "")
            else:
                self.finished_all.emit(results, str(exc))
