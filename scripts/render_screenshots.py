import dataclasses
import math
import os
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.dont_write_bytecode = True
os.environ["QT_QPA_PLATFORM"] = "offscreen"

APP_DIR = Path(__file__).resolve().parent.parent
ARTIFACT_DIR = APP_DIR / "docs"
sys.path.insert(0, str(APP_DIR))

from PyQt6.QtCore import QBuffer, QIODevice, QSettings, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QApplication

from riffle.app import MainWindow, PlaylistDialog, PlaylistPathEditorDialog
from riffle.duplicates import find_duplicates
from riffle.quality import analyze_track_quality
from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload, atomic_set_track_artwork
from riffle.tag_lookup import LookupCandidate, TrackLookupResult
from riffle.ui.dialogs.library_tools import FindDuplicatesDialog
from riffle.ui.dialogs.quality import AudioQualityDialog
from riffle.ui.dialogs.tag_lookup import TagLookupDialog
from riffle.ui.dialogs.tags import TagToFileDialog

app = QApplication(sys.argv)
if Path("/usr/share/icons/breeze").is_dir():
    paths = list(QIcon.themeSearchPaths())
    if "/usr/share/icons" not in paths:
        paths.insert(0, "/usr/share/icons")
    QIcon.setThemeSearchPaths(paths)
    QIcon.setThemeName("breeze")


def _make_sample_cover(hue_shift: int = 0) -> ArtworkPayload:
    img = QImage(600, 600, QImage.Format.Format_RGB32)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 600, 600)
    grad.setColorAt(0.0, QColor(28 + hue_shift, 36, 56 + hue_shift))
    grad.setColorAt(1.0, QColor(74, 42 + hue_shift, 88))
    painter.fillRect(0, 0, 600, 600, grad)
    # Vinyl disc graphic
    painter.setBrush(QColor(20, 20, 24))
    painter.setPen(QPen(QColor(220, 175, 80), 4))
    painter.drawEllipse(90, 90, 420, 420)
    painter.setBrush(QColor(218 - hue_shift, 84 + hue_shift, 72))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(225, 225, 150, 150)
    painter.setBrush(QColor(28, 36, 56))
    painter.drawEllipse(288, 288, 24, 24)
    painter.end()

    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(qbuf, "PNG")
    return ArtworkPayload(data=bytes(qbuf.data()), mime="image/png", width=600, height=600)


def _generate_musical_wav(path: Path, sr: int = 44100, seconds: float = 4.0) -> None:
    """Synthesize a dynamic multi-band stereo signal with transients & full bandwidth for realistic spectrograms."""
    n = int(sr * seconds)
    buf = bytearray(n * 4)
    # Pseudo-random LCG for broadband cymbal/air energy up to Nyquist
    seed = 1337
    nyq = sr * 0.46
    for i in range(n):
        t = i / sr
        # Musical envelope (drum/chord pulses every 0.5s)
        beat_phase = (t * 2.0) % 1.0
        env = 0.28 + 0.62 * math.exp(-4.5 * beat_phase)
        # Harmonic stack + frequency sweep
        sig = (
            0.36 * math.sin(2.0 * math.pi * 220.0 * t)
            + 0.22 * math.sin(2.0 * math.pi * 440.0 * t + 0.4)
            + 0.14 * math.sin(2.0 * math.pi * (1200.0 + 600.0 * math.sin(2.5 * t)) * t)
            + 0.08 * math.sin(2.0 * math.pi * min(7500.0, nyq * 0.5) * t)
        )
        # Broadband hi-hat / air shimmer bursts
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        noise = ((seed / 1073741823.5) - 1.0)
        air_env = 0.22 * math.exp(-12.0 * ((t * 4.0) % 1.0)) + 0.035
        l_val = max(-0.92, min(0.92, env * sig + air_env * noise))
        seed = (1103515245 * seed + 12345) & 0x7FFFFFFF
        noise_r = ((seed / 1073741823.5) - 1.0)
        r_val = max(-0.92, min(0.92, env * (sig * 0.96) + air_env * noise_r))
        struct.pack_into("<hh", buf, i * 4, int(l_val * 32767), int(r_val * 32767))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


sample_tracks = [
    Track(
        abs_path="/Music/Bangla/Artcell/2006 - Oniket Prantor/01 Oniket Prantor.flac",
        rel_path="Bangla/Artcell/2006 - Oniket Prantor/01 Oniket Prantor.flac",
        title="Oniket Prantor",
        artist="Artcell",
        album_artist="Artcell",
        album="Oniket Prantor",
        composer="Artcell",
        genre="Progressive Metal",
        language="Bangla",
        comment="Original CD Rip",
        year=2006,
        raw_date="2006-05-15",
        track_num=1,
        disc_num=1,
        fmt="FLAC",
        is_lossless=True,
        is_hires=False,
        bitrate=985,
        sample_rate=44100,
        bit_depth=16,
        duration=980,
        size=118_400_000,
        has_cover=True,
    ),
    Track(
        abs_path="/Music/Rock/Pink Floyd/1973 - The Dark Side of the Moon/01 Speak to Me.flac",
        rel_path="Rock/Pink Floyd/1973 - The Dark Side of the Moon/01 Speak to Me.flac",
        title="Speak to Me",
        artist="Pink Floyd",
        album_artist="Pink Floyd",
        album="The Dark Side of the Moon",
        composer="Nick Mason",
        genre="Progressive Rock",
        language="English",
        comment="2011 Remaster",
        year=1973,
        raw_date="1973-03-01",
        track_num=1,
        disc_num=1,
        fmt="FLAC",
        is_lossless=True,
        is_hires=True,
        bitrate=2822,
        sample_rate=96000,
        bit_depth=24,
        duration=68,
        size=24_100_000,
        has_cover=True,
    ),
    Track(
        abs_path="/Music/Rock/Pink Floyd/1973 - The Dark Side of the Moon/04 Time.flac",
        rel_path="Rock/Pink Floyd/1973 - The Dark Side of the Moon/04 Time.flac",
        title="Time",
        artist="Pink Floyd",
        album_artist="Pink Floyd",
        album="The Dark Side of the Moon",
        composer="Waters; Gilmour; Wright; Mason",
        genre="Progressive Rock",
        language="English",
        comment="UK Harvest",
        year=1973,
        raw_date="1973-03-01",
        track_num=4,
        disc_num=1,
        fmt="FLAC",
        is_lossless=True,
        is_hires=True,
        bitrate=2910,
        sample_rate=96000,
        bit_depth=24,
        duration=413,
        size=148_500_000,
        has_cover=True,
    ),
    Track(
        abs_path="/Music/Classical/Sakamoto/1996/05 Merry Christmas Mr. Lawrence.m4a",
        rel_path="Classical/Sakamoto/1996/05 Merry Christmas Mr. Lawrence.m4a",
        title="Merry Christmas Mr. Lawrence",
        artist="Ryuichi Sakamoto",
        album_artist="Ryuichi Sakamoto",
        album="1996",
        composer="Ryuichi Sakamoto",
        genre="Modern Classical",
        language="Japanese",
        comment="Trio Arrangement",
        year=1996,
        raw_date="1996",
        track_num=5,
        disc_num=1,
        fmt="ALAC",
        is_lossless=True,
        is_hires=False,
        bitrate=760,
        sample_rate=44100,
        bit_depth=16,
        duration=286,
        size=27_200_000,
        has_cover=True,
    ),
    Track(
        abs_path="/Music/Jazz/Miles Davis/Kind of Blue/01 So What.dsf",
        rel_path="Jazz/Miles Davis/Kind of Blue/01 So What.dsf",
        title="So What",
        artist="Miles Davis",
        album_artist="Miles Davis",
        album="Kind of Blue",
        composer="Miles Davis",
        genre="Modal Jazz",
        language="Instrumental",
        comment="SACD DSD64",
        year=1959,
        raw_date="1959",
        track_num=1,
        disc_num=1,
        fmt="DSF",
        is_lossless=True,
        is_hires=True,
        bitrate=5645,
        sample_rate=2822400,
        bit_depth=1,
        duration=562,
        size=396_500_000,
        has_cover=False,
    ),
]

with tempfile.TemporaryDirectory() as tmp:
    tmp_path = Path(tmp)
    wav_seed = tmp_path / "seed_cd.wav"
    _generate_musical_wav(wav_seed, sr=44100, seconds=5.0)

    real_flac = tmp_path / "01 Oniket Prantor.flac"
    subprocess.run(
        ["/usr/bin/flac", "--silent", "-o", str(real_flac), str(wav_seed)],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    cov = _make_sample_cover(0)
    cov_online = _make_sample_cover(28)
    t0 = dataclasses.replace(sample_tracks[0], abs_path=str(real_flac))
    atomic_set_track_artwork(t0, cov)
    sample_tracks[0] = t0

    # --- 1. Main Window Screenshot ---
    settings = QSettings(str(tmp_path / "shot.ini"), QSettings.Format.IniFormat)
    win = MainWindow(settings=settings)
    win.resize(1400, 820)
    win.folder_edit.setText("~/Music/Library")
    win.on_scan_finished(sample_tracks)
    win.table.sortByColumn(5, Qt.SortOrder.AscendingOrder)
    win.crate_panel.add_tracks([sample_tracks[0], sample_tracks[2], sample_tracks[3]])
    win.table.selectRow(0)
    win._refresh_artwork_panel()

    win.player_bar.current_track = sample_tracks[0]
    win.player_bar.track_label.set_full_text("Artcell — Oniket Prantor  [FLAC · 985 kbps]")
    win.player_bar.seek_slider.setRange(0, 980_000)
    win.player_bar.seek_slider.setValue(262_000)
    win.player_bar.time_label.setText("4:22 / 16:20")
    win.player_bar.setVisible(True)
    win.player_bar.track_label.setVisible(True)

    win.show()
    app.processEvents()
    win.grab().save(str(APP_DIR / "assets" / "screenshot.png"))

    # --- 2. Audio Quality Check & Spectrogram Analyzer Screenshot ---
    # Build real audio files so forensic results and spectrogram are 100% genuine:
    # (a) Fake Lossless: 128k MP3 transcoded into FLAC (clear ~16 kHz brickwall + MDCT signature)
    mp3_tmp = tmp_path / "lossy_128.mp3"
    fake_flac = tmp_path / "02 Comfortably Numb (Web Rip).flac"
    subprocess.run(
        ["/usr/bin/ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(wav_seed), "-b:a", "128k", str(mp3_tmp)],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    subprocess.run(
        ["/usr/bin/ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(mp3_tmp), str(fake_flac)],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    # (b) Fake 24-bit: 16-bit WAV zero-padded into 24-bit FLAC
    padded_flac = tmp_path / "05 Money (24bit Upscaled).flac"
    subprocess.run(
        [
            "/usr/bin/ffmpeg", "-nostdin", "-y", "-loglevel", "error",
            "-i", str(wav_seed), "-af", "aresample=osf=s32", "-sample_fmt", "s32",
            "-bits_per_raw_sample", "24", str(padded_flac),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    # (c) Genuine 24-bit / 96 kHz Hi-Res FLAC
    wav_hires = tmp_path / "seed_96k.wav"
    _generate_musical_wav(wav_hires, sr=96000, seconds=5.0)
    hires_flac = tmp_path / "04 Time.flac"
    subprocess.run(
        [
            "/usr/bin/ffmpeg", "-nostdin", "-y", "-loglevel", "error",
            "-i", str(wav_hires), "-af", "volume=-0.5dB", "-sample_fmt", "s32",
            "-bits_per_raw_sample", "24", str(hires_flac),
        ],
        stdin=subprocess.DEVNULL,
        check=True,
    )

    q_tracks = [
        dataclasses.replace(
            sample_tracks[2],
            abs_path=str(hires_flac),
            duration=5,
            size=hires_flac.stat().st_size,
        ),
        dataclasses.replace(
            sample_tracks[0],
            abs_path=str(real_flac),
            duration=5,
            size=real_flac.stat().st_size,
        ),
        Track(
            abs_path=str(fake_flac),
            rel_path="Rock/Pink Floyd/The Wall/02 Comfortably Numb (Web Rip).flac",
            title="Comfortably Numb (Web Rip)",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Wall",
            composer="Waters; Gilmour",
            genre="Progressive Rock",
            language="English",
            comment="Web Rip",
            year=1979,
            raw_date="1979-11-30",
            track_num=6,
            disc_num=2,
            fmt="FLAC",
            is_lossless=True,
            is_hires=False,
            bitrate=845,
            sample_rate=44100,
            bit_depth=16,
            duration=5,
            size=fake_flac.stat().st_size,
            has_cover=False,
        ),
        Track(
            abs_path=str(padded_flac),
            rel_path="Rock/Pink Floyd/Dark Side/05 Money (24bit Edition).flac",
            title="Money (24bit Edition)",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Dark Side of the Moon",
            composer="Roger Waters",
            genre="Progressive Rock",
            language="English",
            comment="24-bit Web Download",
            year=1973,
            raw_date="1973-03-01",
            track_num=6,
            disc_num=1,
            fmt="FLAC",
            is_lossless=True,
            is_hires=True,
            bitrate=1520,
            sample_rate=44100,
            bit_depth=24,
            duration=5,
            size=padded_flac.stat().st_size,
            has_cover=False,
        ),
    ]

    q_dlg = AudioQualityDialog(
        selected_tracks=q_tracks,
        filtered_tracks=q_tracks,
        all_tracks=q_tracks,
        settings=settings,
        library_root=tmp_path,
        auto_start=False,
        parent=win,
    )
    q_dlg.resize(1240, 760)
    q_dlg.show()
    app.processEvents()

    q_results = [analyze_track_quality(tr, scan_mode="full") for tr in q_tracks]
    for res in q_results:
        q_dlg._on_result_ready(res)
    q_dlg._on_scan_finished(q_results, False)
    app.processEvents()

    # Use Intensity (Spek) palette and select the fake-lossless transcode row
    idx_spek = q_dlg.cmap_combo.findData("intensity")
    if idx_spek >= 0:
        q_dlg.cmap_combo.setCurrentIndex(idx_spek)
    fake_row = q_dlg._find_row_by_path(str(fake_flac))
    if fake_row >= 0:
        q_dlg.table.selectRow(fake_row)
    app.processEvents()
    for sw in list(q_dlg._spec_workers):
        sw.wait(8000)
    app.processEvents()
    q_dlg.grab().save(str(ARTIFACT_DIR / "riffle_quality_spectrogram.png"))
    q_dlg.close()

    # --- 3. Tag -> File Organizer Screenshot ---
    ttf_lib = tmp_path / "Library"
    messy_specs = [
        (sample_tracks[1], "Downloads/pink_floyd_speak_to_me_2011.flac"),
        (sample_tracks[2], "Downloads/04_Time_(UK_Harvest_24-96).flac"),
        (sample_tracks[0], "Bangla_Unsorted/Artcell - Oniket Prantor.flac"),
        (sample_tracks[3], "Sakamoto_1996/track05_merry_christmas.m4a"),
    ]
    messy_tracks = []
    for base_tr, rel_p in messy_specs:
        full_p = ttf_lib / rel_p
        full_p.parent.mkdir(parents=True, exist_ok=True)
        full_p.write_bytes(b"audio")
        messy_tracks.append(
            dataclasses.replace(base_tr, abs_path=str(full_p), rel_path=rel_p)
        )
    ttf_dlg = TagToFileDialog(
        tracks=messy_tracks,
        settings=settings,
        library_root=str(ttf_lib),
        initial_pattern="%albumartist%/%year% - %album%/$num(%track%,2) - %title%",
        initial_base_dir=str(ttf_lib),
        parent=win,
    )
    ttf_dlg.dest_edit.blockSignals(True)
    ttf_dlg.dest_edit.setText("~/Music/Library")
    ttf_dlg.dest_edit.blockSignals(False)
    ttf_dlg.resize(980, 520)
    ttf_dlg.show()
    app.processEvents()
    if ttf_dlg.preview_table.rowCount() > 1:
        ttf_dlg.preview_table.selectRow(1)
    app.processEvents()
    ttf_dlg.grab().save(str(ARTIFACT_DIR / "riffle_tag_to_file.png"))
    ttf_dlg.close()

    # --- 4. Online Auto-Tagger Screenshot ---
    time_cover_flac = tmp_path / "04 Time.flac"
    time_cover_flac.write_bytes(real_flac.read_bytes())
    incomplete_tracks = [
        dataclasses.replace(
            sample_tracks[2],
            abs_path=str(time_cover_flac),
            composer="",
            language="",
            genre="Rock",
            raw_date="2011",
            year=2011,
            track_total=None,
            disc_total=None,
        ),
        dataclasses.replace(
            sample_tracks[1],
            composer="",
            language="",
            genre="Rock",
            raw_date="2011",
            year=2011,
            track_total=None,
        ),
        dataclasses.replace(
            sample_tracks[3],
            composer="",
            language="",
            raw_date="",
            year=None,
        ),
    ]
    lookup_dlg = TagLookupDialog(
        tracks=incomplete_tracks,
        settings=settings,
        auto_start=False,
        parent=win,
    )
    lookup_results = [
        TrackLookupResult(
            track=incomplete_tracks[0],
            query="Pink Floyd - Time",
            candidates=[
                LookupCandidate(
                    source="Hybrid (MusicBrainz + Deezer)",
                    score=98.5,
                    title="Time",
                    artists=["Pink Floyd"],
                    album_artist="Pink Floyd",
                    album="The Dark Side of the Moon",
                    composers=["Roger Waters", "David Gilmour", "Richard Wright", "Nick Mason"],
                    genres=["Progressive Rock", "Psychedelic Rock"],
                    languages=["English"],
                    original_date="1973-03-01",
                    release_date="2011-09-26",
                    track_num=4,
                    track_total=10,
                    disc_num=1,
                    disc_total=1,
                    duration=413,
                )
            ],
        ),
        TrackLookupResult(
            track=incomplete_tracks[1],
            query="Pink Floyd - Speak to Me",
            candidates=[
                LookupCandidate(
                    source="Hybrid (MusicBrainz + Deezer)",
                    score=97.0,
                    title="Speak to Me",
                    artists=["Pink Floyd"],
                    album_artist="Pink Floyd",
                    album="The Dark Side of the Moon",
                    composers=["Nick Mason"],
                    genres=["Progressive Rock"],
                    languages=["English"],
                    original_date="1973-03-01",
                    release_date="2011-09-26",
                    track_num=1,
                    track_total=10,
                    disc_num=1,
                    disc_total=1,
                    duration=68,
                )
            ],
        ),
        TrackLookupResult(
            track=incomplete_tracks[2],
            query="Ryuichi Sakamoto - Merry Christmas Mr. Lawrence",
            candidates=[
                LookupCandidate(
                    source="MusicBrainz",
                    score=95.0,
                    title="Merry Christmas Mr. Lawrence",
                    artists=["Ryuichi Sakamoto"],
                    album_artist="Ryuichi Sakamoto",
                    album="1996",
                    composers=["Ryuichi Sakamoto"],
                    genres=["Modern Classical"],
                    languages=["Instrumental"],
                    original_date="1996-05-17",
                    release_date="1996-05-17",
                    track_num=5,
                    track_total=16,
                    disc_num=1,
                    disc_total=1,
                    duration=286,
                )
            ],
        ),
    ]
    lookup_dlg._cover_payloads[0] = cov_online
    lookup_dlg.apply_lookup_results(lookup_results)
    lookup_dlg._cover_payloads[0] = cov_online
    lookup_dlg._cover_checked[0] = True
    lookup_dlg._render_cover_strip(0)
    lookup_dlg._update_summary()
    lookup_dlg.resize(1020, 680)
    lookup_dlg.show()
    app.processEvents()
    lookup_dlg.grab().save(str(ARTIFACT_DIR / "riffle_auto_tagger.png"))
    lookup_dlg.close()

    # --- 5. Find Duplicates Dialog Screenshot ---
    dup_tracks = [
        sample_tracks[2],  # 24-bit / 96 kHz FLAC (Best)
        dataclasses.replace(
            sample_tracks[2],
            abs_path="/Music/Rock/Pink Floyd/Dark Side (CD Rip)/04 Time.flac",
            rel_path="Rock/Pink Floyd/Dark Side (CD Rip)/04 Time.flac",
            is_hires=False,
            sample_rate=44100,
            bit_depth=16,
            bitrate=912,
            size=47_200_000,
        ),
        dataclasses.replace(
            sample_tracks[2],
            abs_path="/Music/Old_MP3_Archive/Pink Floyd - Time.mp3",
            rel_path="Old_MP3_Archive/Pink Floyd - Time.mp3",
            fmt="MP3",
            is_lossless=False,
            is_hires=False,
            sample_rate=44100,
            bit_depth=0,
            bitrate=320,
            size=16_500_000,
        ),
        dataclasses.replace(
            sample_tracks[0],
            abs_path="/Music/Bangla/Artcell/2006 - Oniket Prantor/01 Oniket Prantor.flac",
        ),  # 16-bit / 44.1 kHz FLAC (Best)
        dataclasses.replace(
            sample_tracks[0],
            abs_path="/Music/Phone_Backup/Artcell - Oniket Prantor (256k).m4a",
            rel_path="Phone_Backup/Artcell - Oniket Prantor (256k).m4a",
            fmt="AAC",
            is_lossless=False,
            is_hires=False,
            sample_rate=44100,
            bit_depth=0,
            bitrate=256,
            size=31_400_000,
        ),
    ]
    dup_dlg = FindDuplicatesDialog(
        all_tracks=dup_tracks,
        filtered_tracks=dup_tracks,
        settings=settings,
        library_root=Path("/Music"),
        parent=win,
    )
    dup_groups = find_duplicates(dup_tracks, mode="artist_title")
    dup_dlg._on_scan_finished(dup_groups)
    dup_dlg.auto_select_lower_quality()
    dup_dlg.resize(980, 520)
    dup_dlg.show()
    app.processEvents()
    dup_dlg.grab().save(str(ARTIFACT_DIR / "riffle_duplicates.png"))
    dup_dlg.close()

    # --- 6. Playlist Builder Dialog Screenshot ---
    pl_dlg = PlaylistDialog(
        "create",
        [sample_tracks[0], sample_tracks[2], sample_tracks[3]],
        sample_tracks,
        "/home/pavel/Music/Library",
        settings,
        win,
    )
    pl_dlg.prefix_combo.setCurrentText("/storage/9C33-6BBD/Music")
    pl_dlg.target_edit.setText("/home/pavel/Music/Playlists/Prog_Favorites.m3u8")
    pl_dlg.resize(740, 480)
    pl_dlg.show()
    app.processEvents()
    pl_dlg.grab().save(str(ARTIFACT_DIR / "riffle_playlist_dialog.png"))
    pl_dlg.close()

    # --- 7. Standalone Playlist Path Editor Dialog Screenshot ---
    sample_pl = tmp_path / "Prog_Favorites.m3u8"
    sample_pl.write_text(
        "#EXTM3U\n"
        "#EXTINF:980,Artcell - Oniket Prantor\n"
        "/home/pavel/Music/Bangla/Artcell/2006 - Oniket Prantor/01 Oniket Prantor.flac\n"
        "#EXTINF:413,Pink Floyd - Time\n"
        "/home/pavel/Music/Rock/Pink Floyd/1973 - The Dark Side of the Moon/04 Time.flac\n"
        "#EXTINF:286,Ryuichi Sakamoto - Merry Christmas Mr. Lawrence\n"
        "/home/pavel/Music/Classical/Sakamoto/1996/05 Merry Christmas Mr. Lawrence.m4a\n",
        encoding="utf-8",
    )
    edit_dlg = PlaylistPathEditorDialog(settings, win)
    edit_dlg.load_playlist(sample_pl)
    edit_dlg.new_prefix_combo.setCurrentText("/storage/9C33-6BBD/Music")
    edit_dlg.resize(740, 520)
    edit_dlg.show()
    app.processEvents()
    edit_dlg.grab().save(str(ARTIFACT_DIR / "riffle_playlist_path_editor.png"))
    edit_dlg.close()
    win.close()
print("All 7 screenshots rendered cleanly.")
