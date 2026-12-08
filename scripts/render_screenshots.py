import os
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
os.environ["QT_QPA_PLATFORM"] = "offscreen"

APP_DIR = Path(__file__).resolve().parent.parent
ARTIFACT_DIR = APP_DIR / "docs"
sys.path.insert(0, str(APP_DIR))

from PyQt6.QtCore import QBuffer, QIODevice, QSettings, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication

from riffle.app import MainWindow, PlaylistDialog, PlaylistPathEditorDialog
from riffle.scanner import Track
from riffle.tag_editor import ArtworkPayload

app = QApplication(sys.argv)


def _make_sample_cover() -> ArtworkPayload:
    img = QImage(600, 600, QImage.Format.Format_RGB32)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad = QLinearGradient(0, 0, 600, 600)
    grad.setColorAt(0.0, QColor(28, 36, 56))
    grad.setColorAt(1.0, QColor(74, 42, 88))
    painter.fillRect(0, 0, 600, 600, grad)
    # Vinyl disc graphic
    painter.setBrush(QColor(20, 20, 24))
    painter.setPen(QPen(QColor(220, 175, 80), 4))
    painter.drawEllipse(90, 90, 420, 420)
    painter.setBrush(QColor(218, 84, 72))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(225, 225, 150, 150)
    painter.setBrush(QColor(28, 36, 56))
    painter.drawEllipse(288, 288, 24, 24)
    painter.end()

    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(qbuf, "PNG")
    return ArtworkPayload(data=bytes(qbuf.data()), mime="image/png", width=600, height=600)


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
    import subprocess
    import wave
    from riffle.tag_editor import atomic_set_track_artwork

    wav_seed = Path(tmp) / "seed.wav"
    with wave.open(str(wav_seed), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(b"\x00" * 44100 * 4)
    real_flac = Path(tmp) / "01 Oniket Prantor.flac"
    subprocess.run(
        ["/usr/bin/flac", "--silent", "-o", str(real_flac), str(wav_seed)],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    cov = _make_sample_cover()
    import dataclasses
    t0 = dataclasses.replace(sample_tracks[0], abs_path=str(real_flac))
    atomic_set_track_artwork(t0, cov)
    sample_tracks[0] = t0

    settings = QSettings(str(Path(tmp) / "shot.ini"), QSettings.Format.IniFormat)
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

    win.show()
    app.processEvents()
    main_shot = win.grab()
    main_shot.save(str(ARTIFACT_DIR / "riffle_artwork_and_f2.png"))
    main_shot.save(str(APP_DIR / "assets" / "screenshot.png"))

    # Capture missing-artwork in-box warning state
    for r in range(win.proxy.rowCount()):
        idx = win.proxy.index(r, 0)
        trk = win._track_from_proxy_index(idx)
        if trk and trk.title == "So What":
            win.table.selectRow(r)
            break
    win._refresh_artwork_panel()
    app.processEvents()
    win.artwork_panel.grab().save(str(ARTIFACT_DIR / "riffle_artwork_missing_warn.png"))

    # Capture non-square low-res bottom artwork warning state
    bad_img = QImage(420, 280, QImage.Format.Format_RGB32)
    bad_img.fill(QColor(48, 68, 108))
    p_bad = QPainter(bad_img)
    p_bad.setPen(QPen(QColor(230, 180, 90), 4))
    p_bad.drawRect(24, 24, 372, 232)
    p_bad.end()
    qbuf = QBuffer()
    qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
    bad_img.save(qbuf, "JPEG")
    bad_payload = ArtworkPayload(
        data=bytes(qbuf.data()), mime="image/jpeg", width=420, height=280
    )
    win.artwork_panel.update_for_selection(
        [sample_tracks[1]], sample_tracks[1], payload=bad_payload, payload_prefetched=True
    )
    app.processEvents()
    win.artwork_panel.grab().save(str(ARTIFACT_DIR / "riffle_artwork_bad_warn.png"))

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
    pl_dlg.resize(720, 470)
    pl_dlg.show()
    app.processEvents()
    pl_dlg.grab().save(str(ARTIFACT_DIR / "riffle_playlist_dialog.png"))
    pl_dlg.close()

    # Capture standalone Playlist Path Editor dialog
    sample_pl = Path(tmp) / "Prog_Favorites.m3u8"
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
    edit_dlg.resize(720, 520)
    edit_dlg.show()
    app.processEvents()
    edit_dlg.grab().save(str(ARTIFACT_DIR / "riffle_playlist_path_editor.png"))
    edit_dlg.close()
    win.close()
