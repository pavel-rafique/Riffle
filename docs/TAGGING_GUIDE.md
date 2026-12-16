# Universal Music Library Tagging & Organization Guide

A practical, player-friendly reference (aligned with MusicBrainz, foobar2000, Poweramp, Symfonium, Jellyfin/Navidrome, hardware DAPs, and **Riffle**).

## 1. The Golden Rule: Artist vs. Album Artist

* **Artist** = Who performs **this specific track**.

* **Album Artist** = Who the **whole album** belongs to — **must be 100% identical on every track of the album**, or music players will split one album into multiple albums.

### Scenario A: Standard Solo / Band Album

All tracks are by the same artist.

* **Track 1:** Artist = Pink Floyd | Album Artist = Pink Floyd | Album = Wish You Were Here

* **Track 2:** Artist = Pink Floyd | Album Artist = Pink Floyd | Album = Wish You Were Here

### Scenario B: Solo Album with a Guest / Featured Artist on One Track

Daft Punk's album *Random Access Memories* has Pharrell Williams featured on *Get Lucky*.

* **Good:**

  * Track 1 (*Give Life Back to Music*): Artist = Daft Punk | Album Artist = Daft Punk

  * Track 8 (*Get Lucky*): Artist = Daft Punk; Pharrell Williams | Album Artist = Daft Punk

* **Bad (splits the album into two!):**

  * Track 8: Album Artist = Daft Punk; Pharrell Williams

### Scenario C: Joint / Split Album by Two Specific Artists

Suppose an album has 5 songs by Artist A and 5 songs by Artist B (or every song is a duet by both), released as a joint album by A & B.

* **Good:**

  * Tracks 1–5: Artist = Artist A | Album Artist = Artist A; Artist B

  * Tracks 6–10: Artist = Artist B | Album Artist = Artist A; Artist B

* **Alternative for older hardware DAPs** (if your DAP only reads the first artist in ; multi-value Album Artist):

  * All 10 tracks: Album Artist = Artist A & Artist B

* **Bad (splits the album in half!):**

  * Tracks 1–5: Album Artist = Artist A

  * Tracks 6–10: Album Artist = Artist B

### Scenario D: Movie Soundtrack (OST) / Compilation / Mixed Album

Different singers on different tracks (e.g. a Bollywood/Bangla film soundtrack or a "90s Hits" compilation).

* **Good:**

  * Track 1: Artist = Arijit Singh | Album Artist = Various Artists | Composer = Pritam

  * Track 2: Artist = Arijit Singh; Shreya Ghoshal | Album Artist = Various Artists | Composer = Pritam

  * Track 3: Artist = Mohit Chauhan | Album Artist = Various Artists | Composer = Pritam

* **Bad:**

  * Putting each track's singer into Album Artist (creates 8 separate 1-song albums).

### Scenario E: Loose Single (No Full Album)

You downloaded just one standalone song.

* **Good:**

  * Artist = Adele | Album Artist = Adele | Album = Easy on Me *(or Easy on Me - Single, or a personal bucket like Singles)* | Track # = 1/1

## 2. Multi-Artist & Featured Artist Rules

### Use `; ` to Separate Multiple Artists

Riffle writes `; `-separated names as true multi-value tags in FLAC, Opus, MP3 (ID3v2.4), and M4A.

* **Good:** Arijit Singh; Shreya Ghoshal

* **Good:** Ed Sheeran; Justin Bieber

* **Bad (messy single strings):**

  * Arijit Singh, Shreya Ghoshal

  * Ed Sheeran × Justin Bieber

  * Arijit Singh & Shreya Ghoshal

  * Daft Punk feat. Pharrell Williams

> **Tip in Riffle:** Use **More Filters ▸ Audit: Multiple Artists (Suspected)** to instantly find messy single-string collaborations and clean them into `; ` format.

### Never Split Real Band / Duo Names

If &, /, ,, or + is part of the artist's actual name, keep it as **one** artist:

* **Keep intact:** AC/DC, Simon & Garfunkel, Earth, Wind & Fire, Tyler, The Creator, Florence + The Machine, Crosby, Stills & Nash, Hall & Oates, Above & Beyond

* **Bad:** AC; DC or Simon; Garfunkel

### Featured Artists (feat. / ft.) — Pick One Style

* **Style 1 (Modern Standard — Recommended):** Put the guest in Artist with ; and keep Title clean.

  * Title = Get Lucky | Artist = Daft Punk; Pharrell Williams

* **Style 2 (Classic Alternative):** Keep (feat. ...) in Title and leave Artist as the main artist only.

  * Title = Get Lucky (feat. Pharrell Williams) | Artist = Daft Punk

* **Bad (duplicated in both):**

  * Title = Get Lucky (feat. Pharrell Williams) | Artist = Daft Punk; Pharrell Williams

## 3. Title, Album, Track # & Disc #

### Title

Keep it clean, with meaningful version qualifiers in parentheses:

* **Good:** Hotel California, Hotel California (Live), Creep (Acoustic), Time (2011 Remaster)

* **Bad:** 01 - Hotel California [320kbps] (Official Audio) [YouTube].mp3

### Album

Identical spelling and capitalization across all tracks of the album. Put edition info in parentheses only if you distinguish editions:

* **Good:** The Dark Side of the Moon or The Dark Side of the Moon (2011 Remaster)

* **Bad:** Track 1 has Dark Side Of The Moon and Track 2 has The Dark Side of the Moon (creates 2 albums!).

### Track # & Disc #

* **Single-disc album (10 tracks):**

  * Track # = 1/10, 2/10, …, 10/10 | Disc # = *(blank or 1/1)*

* **Multi-disc album (2 discs):**

  * Disc 1: Disc # = 1/2, Track # = 1/12 … 12/12

  * Disc 2: Disc # = 2/2, Track # = 1/10 … 10/10

* **Bad:** Numbering Disc 2 as tracks 13–22 while also setting Disc # = 2/2, or leaving Disc # blank on a 2-disc album (causes Track 1 of Disc 1 and Track 1 of Disc 2 to interleave!).

## 4. Year / Date

* **Full date known:** YYYY-MM-DD → e.g. 1973-03-01

* **Only year known:** YYYY → e.g. 1973

* **Bad:** 03/01/1973, March 1973, 1973-00-00

* **Remasters / Reissues:** Prefer the **original release date** (1973-03-01) so decade filters (70s) stay accurate, and note the remaster in Album (The Dark Side of the Moon (2011 Remaster)).

## 5. Genre, Language & Composer

### Genre

Keep a small, consistent personal vocabulary (around 15–30 genres) and use at most 2–3 separated by ; :

* **Good:** Rock, Rock; Progressive Rock, Jazz; Fusion, Pop, Classical, Soundtrack

* **Bad:** Alternative Indie Post-Punk Revival 2000s Guitar Rock or having both Hip-Hop, Hip Hop, and Rap/Hip-Hop as separate genres.

### Language

Use consistent full English names; separate bilingual songs with ; :

* **Good:** English, Bangla, Hindi, Instrumental, Bangla; English

* **Bad:** Mixing Bengali, Bangla, BN, and ben across different songs.

### Composer

* **Film soundtracks / Classical / Instrumental:** Always fill Composer (e.g. A. R. Rahman, Hans Zimmer, Ludwig van Beethoven).

* **Standard bands/pop:** Optional (can be left blank or filled with songwriters).

## 6. Cover Art

* **Format:** JPEG (smaller and universally supported on every DAP/car stereo).

* **Shape:** **Square (1:1)** (e.g. 1000×1000 or 1200×1200).

* **Resolution:** **600×600 to 1500×1500 px** (sharp on high-DPI screens without wasting storage).

* **File size:** **Under 1–2 MB**.

* **Consistency:** Embed the same cover art in every track of the album.

* **Avoid:** Tiny blurry art (< 500px), huge uncompressed PNGs (> 3–5 MB, which slow down DAPs), or non-square screenshots with black bars.

## 7. Folder & Filename Structure

Always organize folders by **Album Artist** (never Artist) so guest features and soundtracks stay in one folder. Zero-pad track numbers (01, 02, …, 10) so file managers sort tracks in order.

### Standard Album

```
Music/
└── Pink Floyd/
    └── 1973 - The Dark Side of the Moon/
        ├── 01 - Speak to Me.flac
        ├── 02 - Breathe (In the Air).flac
        └── ...
```

Riffle Tag→File pattern: %albumartist%/%year% - %album%/%track% - %title%

### Multi-Disc Album

```
Music/
└── Pink Floyd/
    └── 1979 - The Wall/
        ├── Disc 1/
        │   ├── 01 - In the Flesh?.flac
        │   └── ...
        └── Disc 2/
            ├── 01 - Hey You.flac
            └── ...
```

Riffle Tag→File pattern: %albumartist%/%year% - %album%/Disc %disc%/%track% - %title%

### Compilation / Soundtrack

```
Music/
└── Various Artists/
    └── 2013 - Yeh Jawaani Hai Deewani/
        ├── 01 - Pritam - Badtameez Dil.flac
        ├── 02 - Benny Dayal; Shalmali Kholgade - Balam Pichkari.flac
        └── ...
```

Riffle Tag→File pattern: %albumartist%/%year% - %album%/%track% - %artist% - %title%

## 8. ReplayGain (Volume Normalization)

* **Full albums:** Scan in **Album Mode**.

  * Writes *both* **Track Gain** and **Album Gain** — players automatically use Album Gain when listening to an album (preserving quiet/loud track dynamics) and Track Gain when shuffling.

* **Loose singles / random mix folders:** Scan in **Track Mode**.

* **Rule:** Never permanently alter audio waveform volume (avoid destructive MP3Gain/re-encoding); always use ReplayGain metadata tags.

## Quick Checklist Before Moving New Downloads Into Your Library

1. Artist has actual track performer(s), separated with ; (real band names intact).

2. Album Artist is identical on every track of the album (Various Artists for soundtracks/compilations).

3. Album, Title, Track # (and Disc # if multi-disc) are clean and consistent.

4. Year/Date (YYYY or YYYY-MM-DD), Genre, and Language are filled.

5. Square JPEG cover art (600–1500 px, < 2 MB) is embedded.

6. ReplayGain scanned (Album mode for albums, Track mode for singles).

7. Organized into %albumartist%/%year% - %album%/... folders.
