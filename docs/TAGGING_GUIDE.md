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

### Scenario C: Joint / Split Album by Two or Three Specific Artists

Suppose an album has 5 songs by Artist A and 5 songs by Artist B (plus a duet by both), released as a joint album by A & B.

* **Best of Both Worlds (Modern Apps + Older DAPs — Recommended):**

  * Tracks 1–5: Artist = Artist A | Album Artist = Artist A & Artist B

  * Tracks 6–9: Artist = Artist B | Album Artist = Artist A & Artist B

  * Track 10 (duet): Artist = Artist A; Artist B | Album Artist = Artist A & Artist B

  * For 3 artists: Artist = Bismil; Salim–Sulaiman; Khan Bros | Album Artist = Bismil, Salim–Sulaiman & Khan Bros

  * For 4+ artists / big ensembles: Album Artist = Various Artists *(keeps folder names short and tidy)*

* **Modern-Apps-Only Alternative:**

  * All tracks: Album Artist = Artist A; Artist B *(some older hardware DAPs only read the first artist when Album Artist uses `;`)*

* **Bad (splits the album in half!):**

  * Tracks 1–5: Album Artist = Artist A

  * Tracks 6–10: Album Artist = Artist B

### Scenario D: Movie Soundtrack (OST) / Compilation / Mixed Album

* **Single-Composer Film Soundtrack** *(one music director composed the whole movie, e.g. Rockstar by A. R. Rahman, Yeh Jawaani Hai Deewani by Pritam):*

  * Set **Album Artist** to the **Music Director** (not Various Artists, and do **not** mix singers into Album Artist).

  * Track 1: Artist = Mohit Chauhan | Album Artist = A. R. Rahman | Composer = A. R. Rahman

  * Track 2: Artist = A. R. Rahman; Javed Ali; Mohit Chauhan | Album Artist = A. R. Rahman | Composer = A. R. Rahman

  * Keeps the whole movie grouped as one album AND lets you browse folders by composer (`A. R. Rahman/Rockstar/`).

* **Multi-Composer Film Soundtrack or Mixed Compilation** *(4–5 different composers like Aashiqui 2, or a "90s Hits" compilation):*

  * Track 1: Artist = Arijit Singh | Album Artist = Various Artists | Composer = Mithoon

  * Track 2: Artist = Arijit Singh; Palak Muchhal | Album Artist = Various Artists | Composer = Jeet Gannguli

* **Bad:**

  * Putting each track's singer(s) into Album Artist (e.g. `A. R. Rahman, Kumar Sanu & Alka Yagnik`) — splits one movie into separate albums and folders!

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

### Never Split Real Band / Duo Names or Name Suffixes

If &, /, ,, or + is part of the artist's actual name (or a suffix like Jr. / Sr.), keep it as **one** artist:

* **Keep intact:** AC/DC *(no spaces around `/`)*, Simon & Garfunkel, Earth, Wind & Fire, Tyler, The Creator, Florence + The Machine, Crosby, Stills & Nash, Hall & Oates, Above & Beyond, Grover Washington, Jr., Sammy Davis, Jr.

* **FAT32 / Windows Note:** Use a normal period `.` inside tags (`Grover Washington, Jr.`). Riffle's **Tag → File** organizer automatically strips trailing dots and sanitizes `/` when creating folders/filenames on disk.

* **Bad:** AC; DC, AC / DC, or Simon; Garfunkel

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

Identical spelling and capitalization across all tracks of the album. Put edition info in parentheses only if you distinguish editions, and drop long streaming suffixes like `(Original Motion Picture Soundtrack)`:

* **Good:** The Dark Side of the Moon, The Dark Side of the Moon (2011 Remaster), Rang *(or short Rang (OST) if you prefer a marker)*

* **Bad:** Rang (Original Motion Picture Soundtrack), or Track 1 having Dark Side Of The Moon while Track 2 has The Dark Side of the Moon (creates 2 albums!).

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

* **Movie Soundtracks (Desktop + Phone Friendly):**

  * Always use **Soundtrack** as the universal base genre — don't write long phrases like `Original Motion Picture Soundtrack` or `Hindi Movie Soundtracks` (the **Language** tag already stores `Hindi`, `Bangla`, `English`, etc.).

  * If you browse by Genre on phone apps (which often lack a Languages tab), add a short second tag only for categories you have many songs in:

    * Hindi movies: `Soundtrack; Bollywood` *(Bollywood is the standard genre/industry name; Language = Hindi)*

    * Bangla movies: `Soundtrack; Bangla`

    * Anime / Korean / Tamil: `Soundtrack; Anime`, `Soundtrack; K-Drama`, `Soundtrack; Tamil`

    * Other / occasional languages: plain `Soundtrack`

* **Bad:** Original Motion Picture Soundtrack, Hindi Movie Soundtracks, Alternative Indie Post-Punk Revival 2000s Guitar Rock, or having both Hip-Hop, Hip Hop, and Rap/Hip-Hop as separate genres.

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

Always organize folders by **Album Artist** (never Artist) so guest features, joint albums, and soundtracks stay in one folder. Zero-pad track numbers (`$num(%track%,2)` → 01, 02, …, 10) so file managers sort tracks in order.

* **Filename artist:** Put **`$join(%artist%)`** (the track's actual singer(s), not Album Artist) in the filename. Riffle's `$join(%artist%)` leaves `; ` intact inside your tags while writing natural filenames on disk (`Alka Yagnik & Kumar Sanu`, `A. R. Rahman, Javed Ali & Mohit Chauhan`).

### Recommended Universal Pattern (All Albums & Soundtracks)

```
Music/
├── Pink Floyd/
│   └── The Dark Side of the Moon/
│       ├── 01 - Speak to Me - Pink Floyd.flac
│       └── 02 - Breathe (In the Air) - Pink Floyd.flac
├── A. R. Rahman/
│   └── Rockstar/
│       ├── 01 - Phir Se Ud Chala - Mohit Chauhan.flac
│       └── 03 - Kun Faya Kun - A. R. Rahman, Javed Ali & Mohit Chauhan.flac
├── Artist A & Artist B/
│   └── Midnight Sessions/
│       ├── 01 - Song One - Artist A.flac
│       └── 10 - Finale - Artist A & Artist B.flac
└── Various Artists/
    └── Aashiqui 2/
        ├── 01 - Tum Hi Ho - Arijit Singh.flac
        └── 02 - Meri Aashiqui - Arijit Singh & Palak Muchhal.flac
```

Riffle Tag→File pattern: `%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)`

*(Optional: include year in folder name with `%albumartist%/%year% - %album%/$num(%track%,2) - %title% - $join(%artist%)`)*

### Multi-Disc Album

```
Music/
└── Pink Floyd/
    └── The Wall/
        ├── Disc 1/
        │   ├── 01 - In the Flesh - Pink Floyd.flac
        │   └── ...
        └── Disc 2/
            ├── 01 - Hey You - Pink Floyd.flac
            └── ...
```

Riffle Tag→File pattern: `%albumartist%/%album%/Disc %disc%/$num(%track%,2) - %title% - $join(%artist%)`

## 8. ReplayGain (Volume Normalization)

* **Full albums:** Scan in **Album Mode**.

  * Writes *both* **Track Gain** and **Album Gain** — players automatically use Album Gain when listening to an album (preserving quiet/loud track dynamics) and Track Gain when shuffling.

* **Loose singles / random mix folders:** Scan in **Track Mode**.

* **Rule:** Never permanently alter audio waveform volume (avoid destructive MP3Gain/re-encoding); always use ReplayGain metadata tags.

## Quick Checklist Before Moving New Downloads Into Your Library

1. Artist has actual track performer(s), separated with ; (real band names intact).

2. Album Artist is identical on every track of the album (Music Director for single-composer soundtracks, `A & B` / `A, B & C` for 2–3 artist joint albums, `Various Artists` for multi-composer soundtracks & compilations).

3. Album (drop `(Original Motion Picture Soundtrack)`), Title, Track # (and Disc # if multi-disc) are clean and consistent.

4. Year/Date (YYYY or YYYY-MM-DD), Genre (`Soundtrack` / `Soundtrack; Bollywood` for film music), and Language are filled.

5. Square JPEG cover art (600–1500 px, < 2 MB) is embedded.

6. ReplayGain scanned (Album mode for albums, Track mode for singles).

7. Organized with `%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)`.
