import dataclasses
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.dont_write_bytecode = True
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Point XDG_DATA_HOME to a temp dir during tests so QFile.moveToTrash never touches real user Trash
_TEST_XDG_DIR = tempfile.TemporaryDirectory()
os.environ["XDG_DATA_HOME"] = _TEST_XDG_DIR.name

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

from mutagen.id3 import APIC, COMM, ID3, TALB, TCOM, TCON, TDOR, TDRC, TIT2, TLAN, TPE1, TPE2, TPOS, TRCK, TXXX
from mutagen.mp4 import MP4FreeForm
from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

import main as entrypoint_main
from riffle.file_ops import TransferWorker, TrashWorker, check_disk_space, sha256_file
from riffle.tag_editor import (
    _apply_artwork_to_audio,
    _apply_mp4_changes,
    _apply_vorbis_or_ape_changes,
    _atomic_mutate_track,
    atomic_set_track_artwork,
    atomic_update_track_tags,
    extract_track_artwork,
    prepare_artwork_payload,
)
from riffle.app import (
    ArtworkThumb,
    MainWindow,
    PlaylistDialog,
    PlaylistPathEditorDialog,
    SpotifyImportDialog,
    TransferDialog,
    UNTAGGED_FILTER,
    build_artist_album_text,
    build_release_date_query,
    build_web_lookup_url,
    load_app_icon,
    make_move_icon,
    parse_duration_input,
    parse_search_query,
)
from riffle.playlist import (
    analyze_playlist_update,
    append_to_playlist,
    create_playlist,
    detect_common_path_prefix,
    detect_playlist_settings,
    inspect_playlist_entries,
    load_playlist_tracks_standalone,
    resolve_playlist_tracks,
    rewrite_playlist_entry,
    save_rewritten_playlist,
)
from riffle.scanner import (
    ScanWorker,
    Track,
    _TagReader,
    _detect_format_and_quality,
    collect_audio_files_from_paths,
    read_track_metadata,
)
from riffle.spotify import (
    SpotifyPlaylistResult,
    SpotifyTrack,
    export_missing_tracks,
    extract_spotify_playlist_id,
    match_spotify_tracks_to_library,
    parse_spotify_api_items,
    parse_spotify_csv,
    parse_spotify_embed_html,
)
from riffle.undo import (
    CrateSnapshotAction,
    PlaylistFileAction,
    UndoManager,
)

app = QApplication.instance() or QApplication(sys.argv)


def _write_silent_wav(path: Path, seconds: int = 1, sample_rate: int = 44100, sampwidth: int = 2):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00" * (sample_rate * 2 * sampwidth * seconds))


def _make_track(**overrides) -> Track:
    defaults = dict(
        abs_path="/tmp/lib/Artist/Album/01 Song.flac",
        rel_path="Artist/Album/01 Song.flac",
        title="Song",
        artist="Artist",
        album_artist="Artist",
        album="Album",
        composer="Composer",
        genre="Rock",
        language="English",
        comment="Original Pressing",
        year=1979,
        raw_date="1979",
        track_num=1,
        disc_num=1,
        fmt="FLAC",
        is_lossless=True,
        is_hires=False,
        bitrate=950,
        sample_rate=44100,
        bit_depth=16,
        duration=240,
        size=28_000_000,
        has_cover=True,
    )
    defaults.update(overrides)
    return Track(**defaults)


class TestScannerAndTags(unittest.TestCase):
    def test_wav_id3_language_multi_tags_and_zero_tdor_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "Library"
            mp3_path = lib / "Rock" / "03 Test.mp3"
            mp3_path.parent.mkdir(parents=True, exist_ok=True)
            mp3_frame = bytes([0xFF, 0xFB, 0x90, 0x64]) + b"\x00" * 413
            mp3_path.write_bytes(mp3_frame * 80)

            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Echoes of Time"]))
            tags.add(TPE1(encoding=3, text=["Pink Floyd", "Guest"]))
            tags.add(TPE2(encoding=3, text=["Pink Floyd"]))
            tags.add(TALB(encoding=3, text=["Meddle"]))
            tags.add(TCOM(encoding=3, text=["Gilmour; Wright"]))
            tags.add(TCON(encoding=3, text=["Progressive Rock", "Psychedelic"]))
            tags.add(TLAN(encoding=3, text=["English"]))
            tags.add(TDOR(encoding=3, text=["0000"]))
            tags.add(TDRC(encoding=3, text=["1971-10-31"]))
            tags.add(TRCK(encoding=3, text=["6/6"]))
            tags.add(TPOS(encoding=3, text=["1/1"]))
            tags.add(COMM(encoding=3, lang="eng", desc="iTunNORM", text=["00001234"]))
            tags.add(COMM(encoding=3, lang="eng", desc="", text=["UK First Issue"]))
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/png",
                    type=3,
                    desc="Cover",
                    data=b"\x89PNG\r\n\x1a\n",
                )
            )
            tags.save(str(mp3_path))

            trk = read_track_metadata(mp3_path, lib)
            self.assertEqual(trk.title, "Echoes of Time")
            self.assertEqual(trk.artist, "Pink Floyd; Guest")
            self.assertEqual(trk.language, "English")
            self.assertEqual(trk.comment, "UK First Issue")
            self.assertEqual(trk.year, 1971)
            self.assertEqual(trk.track_num, 6)
            self.assertTrue(trk.has_cover)

    def test_mp4_freeform_language_trkn_and_alac_detection(self):
        class DummyAudio:
            def __init__(self, tags, pictures=None):
                self.tags = tags
                self.pictures = pictures or []

        class DummyInfo:
            def __init__(self, codec):
                self.codec = codec

        mp4_tags = {
            "\xa9nam": ["Merry Christmas Mr. Lawrence"],
            "----:com.apple.iTunes:LANGUAGE": [MP4FreeForm(b"Japanese")],
            "trkn": [(5, 12)],
            "disk": [(2, 2)],
            "covr": [b"fakejpeg"],
        }
        reader = _TagReader(DummyAudio(mp4_tags))
        self.assertEqual(
            reader.get_str(
                exact_keys=("TLAN", "elng", "\xa9lan"),
                lower_keys=("language", "lang"),
                custom_keys=("language", "lang"),
            ),
            "Japanese",
        )
        self.assertEqual(reader.get_num(exact_keys=("trkn",)), 5)
        self.assertEqual(reader.get_num(exact_keys=("disk",)), 2)

        fmt_alac, lossless_alac, hires_alac = _detect_format_and_quality(
            ".m4a", DummyInfo("alac"), 96000, 24
        )
        self.assertEqual((fmt_alac, lossless_alac, hires_alac), ("ALAC", True, True))


class TestAtomicTagAndArtworkEditor(unittest.TestCase):
    def test_atomic_tag_roundtrip_rollback_and_artwork_add_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Lib"
            mp3_path = lib / "Rock" / "03 Test.mp3"
            mp3_path.parent.mkdir(parents=True, exist_ok=True)
            mp3_frame = bytes([0xFF, 0xFB, 0x90, 0x64]) + b"\x00" * 413
            mp3_path.write_bytes(mp3_frame * 100)

            # Synthesize a 320x320 PNG cover image & a BMP image via QImage
            png_path = root / "cover.png"
            bmp_path = root / "cover.bmp"
            qimg = QImage(320, 320, QImage.Format.Format_RGB32)
            qimg.fill(QColor(40, 120, 200))
            self.assertTrue(qimg.save(str(png_path), "PNG"))
            self.assertTrue(qimg.save(str(bmp_path), "BMP"))

            # Initialize MP3 with existing cover art, TDOR=2011, TXXX:LANGUAGE, TRCK=3/10
            tags = ID3()
            tags.add(TIT2(encoding=3, text=["Old Title"]))
            tags.add(TPE1(encoding=3, text=["Old Artist"]))
            tags.add(TDOR(encoding=3, text=["2011"]))
            tags.add(TRCK(encoding=3, text=["3/10"]))
            tags.add(TXXX(encoding=3, desc="LANGUAGE", text=["OldLang"]))
            tags.add(
                APIC(
                    encoding=3,
                    mime="image/png",
                    type=3,
                    desc="Cover",
                    data=png_path.read_bytes(),
                )
            )
            tags.save(str(mp3_path))

            trk0 = read_track_metadata(mp3_path, lib)
            self.assertTrue(trk0.has_cover)
            self.assertEqual(trk0.year, 2011)

            # 1. Atomic text tag edit must preserve APIC cover art & update all 11 fields
            trk1 = atomic_update_track_tags(
                trk0,
                {
                    "title": "New Title",
                    "artist": "Pink Floyd; Guest",
                    "album_artist": "Pink Floyd",
                    "album": "Animals",
                    "composer": "Roger Waters",
                    "genre": "Progressive Rock; Art Rock",
                    "language": "English",
                    "comment": "1977 UK Pressing",
                    "date": "1977",
                    "track_num": "4",
                    "disc_num": "1",
                },
                library_root=lib,
            )
            self.assertEqual(trk1.title, "New Title")
            self.assertEqual(trk1.artist, "Pink Floyd; Guest")
            self.assertEqual(trk1.album_artist, "Pink Floyd")
            self.assertEqual(trk1.album, "Animals")
            self.assertEqual(trk1.composer, "Roger Waters")
            self.assertEqual(trk1.genre, "Progressive Rock; Art Rock")
            self.assertEqual(trk1.language, "English")
            self.assertEqual(trk1.comment, "1977 UK Pressing")
            self.assertEqual(trk1.year, 1977)
            self.assertEqual(trk1.track_num, 4)
            self.assertEqual(trk1.disc_num, 1)
            self.assertTrue(trk1.has_cover)
            # No leftover .riffle_tmp files
            self.assertEqual(list(mp3_path.parent.glob("*.riffle_tmp*")), [])

            # 2. Rollback safety: mid-save error must leave file byte-for-byte identical
            hash_before = sha256_file(mp3_path)
            with self.assertRaises(RuntimeError):
                _atomic_mutate_track(
                    trk1,
                    lambda _a: (_ for _ in ()).throw(RuntimeError("Simulated failure")),
                    lib,
                )
            self.assertEqual(sha256_file(mp3_path), hash_before)
            self.assertEqual(list(mp3_path.parent.glob("*.riffle_tmp*")), [])

            # 3. Remove cover artwork -> has_cover becomes False, text tags stay intact!
            trk_no_art = atomic_set_track_artwork(trk1, None, library_root=lib)
            self.assertFalse(trk_no_art.has_cover)
            self.assertIsNone(extract_track_artwork(mp3_path))
            self.assertEqual(trk_no_art.title, "New Title")
            self.assertEqual(trk_no_art.year, 1977)

            # 4. Embed BMP artwork (auto-converted to lossless PNG) into untagged WAV
            wav_path = lib / "Wave" / "01 Untagged.wav"
            _write_silent_wav(wav_path, seconds=1)
            wav_trk0 = read_track_metadata(wav_path, lib)
            self.assertFalse(wav_trk0.has_cover)

            art_payload = prepare_artwork_payload(bmp_path)
            self.assertEqual(art_payload.mime, "image/png")
            self.assertEqual((art_payload.width, art_payload.height), (320, 320))

            wav_trk1 = atomic_set_track_artwork(wav_trk0, art_payload, library_root=lib)
            self.assertTrue(wav_trk1.has_cover)
            extracted = extract_track_artwork(wav_path)
            self.assertIsNotNone(extracted)
            self.assertEqual((extracted.width, extracted.height, extracted.mime), (320, 320, "image/png"))

            # 5. Direct F2 setData + ArtworkPanel integration in MainWindow
            settings = QSettings(str(root / "f2.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.on_scan_finished([trk_no_art, wav_trk1])

            # Select MP3 row and edit Language via F2 (proxy.setData EditRole)
            for r in range(win.proxy.rowCount()):
                p_idx = win.proxy.index(r, 5)  # Language column
                cand = win._track_from_proxy_index(p_idx)
                if cand and cand.abs_path == trk_no_art.abs_path:
                    win.table.selectRow(r)
                    ok = win.proxy.setData(p_idx, "Bangla", Qt.ItemDataRole.EditRole)
                    self.assertTrue(ok)
                    break

            # Pump event loop for QTimer.singleShot(0) + MetadataWriteWorker
            for _ in range(40):
                app.processEvents()
                if win.meta_worker and win.meta_worker.isRunning():
                    win.meta_worker.wait(50)
            app.processEvents()

            refreshed_disk = read_track_metadata(mp3_path, lib)
            self.assertEqual(refreshed_disk.language, "Bangla")
            self.assertGreaterEqual(win.language_combo.findText("Bangla"), 0)

            # Test setting artwork on selected MP3 directly through MainWindow.set_artwork_from_path
            win.set_artwork_from_path(png_path)
            for _ in range(40):
                app.processEvents()
                if win.meta_worker and win.meta_worker.isRunning():
                    win.meta_worker.wait(50)
            app.processEvents()

            self.assertIsNotNone(win.artwork_panel.current_payload)
            self.assertEqual(win.artwork_panel.current_payload.width, 320)
            win.close()

    def test_real_flac_and_opus_tag_and_artwork_roundtrip(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "FlacLib"
            wav_src = root / "seed.wav"
            _write_silent_wav(wav_src, seconds=1, sample_rate=44100, sampwidth=2)

            flac_path = lib / "Album" / "01 RealTrack.flac"
            opus_path = lib / "Album" / "02 RealOpus.opus"
            flac_path.parent.mkdir(parents=True, exist_ok=True)

            import shutil
            flac_bin = shutil.which("flac") or ("/usr/bin/flac" if os.path.exists("/usr/bin/flac") else None)
            ffmpeg_bin = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
            if flac_bin:
                subprocess.run(
                    [flac_bin, "--silent", "-o", str(flac_path), str(wav_src)],
                    stdin=subprocess.DEVNULL,
                    check=True,
                )
            else:
                subprocess.run(
                    [ffmpeg_bin, "-nostdin", "-loglevel", "error", "-y", "-i", str(wav_src), "-c:a", "flac", str(flac_path)],
                    stdin=subprocess.DEVNULL,
                    check=True,
                )
            subprocess.run(
                [
                    ffmpeg_bin,
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(wav_src),
                    "-c:a",
                    "libopus",
                    str(opus_path),
                ],
                stdin=subprocess.DEVNULL,
                check=True,
            )

            cover_jpg = root / "cover.jpg"
            img = QImage(500, 500, QImage.Format.Format_RGB32)
            img.fill(QColor(180, 60, 90))
            self.assertTrue(img.save(str(cover_jpg), "JPG"))
            payload = prepare_artwork_payload(cover_jpg)
            self.assertEqual(payload.mime, "image/jpeg")

            for audio_file in (flac_path, opus_path):
                t0 = read_track_metadata(audio_file, lib)
                self.assertFalse(t0.has_cover)

                t1 = atomic_update_track_tags(
                    t0,
                    {
                        "title": "Oniket Prantor",
                        "artist": "Artcell",
                        "album": "Oniket Prantor",
                        "language": "Bangla",
                        "genre": "Progressive Metal; Rock",
                        "date": "2006",
                        "track_num": "1/10",
                        "composer": "Artcell",
                        "comment": "Studio Master",
                    },
                    library_root=lib,
                )
                self.assertEqual(t1.title, "Oniket Prantor")
                self.assertEqual(t1.language, "Bangla")
                self.assertEqual(t1.genre, "Progressive Metal; Rock")
                self.assertEqual(t1.year, 2006)
                self.assertEqual(t1.track_num, 1)

                # Embed JPEG cover art
                t2 = atomic_set_track_artwork(t1, payload, library_root=lib)
                self.assertTrue(t2.has_cover)
                ext_art = extract_track_artwork(audio_file)
                self.assertIsNotNone(ext_art)
                self.assertEqual((ext_art.width, ext_art.height, ext_art.mime), (500, 500, "image/jpeg"))

                # Remove cover art and confirm tags remain untouched
                t3 = atomic_set_track_artwork(t2, None, library_root=lib)
                self.assertFalse(t3.has_cover)
                self.assertIsNone(extract_track_artwork(audio_file))
                self.assertEqual(t3.language, "Bangla")
                self.assertEqual(t3.year, 2006)
                self.assertEqual(list(audio_file.parent.glob("*.riffle_tmp*")), [])


class TestCopyMoveTrashAndPlaylists(unittest.TestCase):
    def test_sd_card_playlist_and_copy_same_file_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sd_card = root / "SD_Music"
            f1 = sd_card / "Art1" / "Alb1" / "01 One.wav"
            f2 = sd_card / "Art2" / "Alb2" / "02 Two.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)

            t1 = _make_track(
                abs_path=str(f1),
                rel_path="Art1/Alb1/01 One.wav",
                title="One",
                size=f1.stat().st_size,
            )
            t2 = _make_track(
                abs_path=str(f2),
                rel_path="Art2/Alb2/02 Two.wav",
                title="Two",
                size=f2.stat().st_size,
            )

            # Saving playlist directly inside SD card folder is now permitted
            pl_inside = sd_card / "Playlists" / "favorites.m3u8"
            create_playlist(
                output_path=pl_inside,
                tracks=[t1],
                library_root=sd_card,
                custom_prefix="",
                relative_to_dir=pl_inside.parent,
            )
            self.assertTrue(pl_inside.is_file())
            matched, unmatched = resolve_playlist_tracks(pl_inside, [t1, t2])
            self.assertEqual(matched, [t1])
            self.assertEqual(unmatched, [])

            # Self-overwrite guard: copying onto the exact same path must skip without truncating
            orig_size = f1.stat().st_size
            same_worker = TransferWorker([t1], str(sd_card), mode="copy", preserve_structure=True)
            res = []
            same_worker.finished_transfer.connect(lambda *args: res.append(args))
            same_worker.run()
            succeeded, skipped, failed, errors, _, _ = res[0]
            self.assertEqual((succeeded, skipped, failed, errors), (0, 1, 0, []))
            self.assertEqual(f1.stat().st_size, orig_size)

    def test_verified_move_and_mismatch_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "Source"
            dst_dir = root / "Archive"

            f1 = src_dir / "Artist" / "01 SongA.bin"
            f2 = src_dir / "Artist" / "02 SongB.bin"
            f1.parent.mkdir(parents=True, exist_ok=True)
            payload_a = os.urandom(256 * 1024)
            payload_b = os.urandom(128 * 1024)
            f1.write_bytes(payload_a)
            f2.write_bytes(payload_b)
            expected_hash_a = sha256_file(f1)

            t1 = _make_track(
                abs_path=str(f1),
                rel_path="Artist/01 SongA.bin",
                title="SongA",
                size=len(payload_a),
            )
            t2 = _make_track(
                abs_path=str(f2),
                rel_path="Artist/02 SongB.bin",
                title="SongB",
                size=len(payload_b),
            )

            # Plant a DIFFERENT file at SongB's destination with skip_existing=True:
            # Move MUST refuse to delete f2!
            conflict_dst = dst_dir / "Artist" / "02 SongB.bin"
            conflict_dst.parent.mkdir(parents=True, exist_ok=True)
            conflict_dst.write_bytes(b"DIFFERENT_BYTES" * 100)

            mv_worker = TransferWorker(
                [t1, t2],
                str(dst_dir),
                mode="move",
                preserve_structure=True,
                skip_existing=True,
            )
            mv_res = []
            mv_worker.finished_transfer.connect(lambda *args: mv_res.append(args))
            mv_worker.run()

            succeeded, skipped, failed, errors, dest_entries, moved_pairs = mv_res[0]
            self.assertEqual(succeeded, 1)
            self.assertEqual(failed, 1)
            self.assertEqual(len(errors), 1)

            # f1 was verified and permanently deleted from source
            moved_f1 = dst_dir / "Artist" / "01 SongA.bin"
            self.assertFalse(f1.exists())
            self.assertTrue(moved_f1.is_file())
            self.assertEqual(sha256_file(moved_f1), expected_hash_a)
            self.assertEqual(moved_pairs, [(str(f1), moved_f1.resolve())])

            # f2 was kept 100% intact because destination had different content!
            self.assertTrue(f2.is_file())
            self.assertEqual(f2.read_bytes(), payload_b)

    def test_move_to_trash_worker_and_restoration_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Path(tmp) / "TrashMe.flac"
            song.write_bytes(b"FLAC_TEST_DATA")
            t = _make_track(abs_path=str(song), rel_path="TrashMe.flac", size=14)

            tw = TrashWorker([t])
            res = []
            tw.finished_trash.connect(lambda *args: res.append(args))
            tw.run()

            trashed, failed, errors, paths = res[0]
            self.assertEqual((trashed, failed, errors), (1, 0, []))
            self.assertEqual(paths, [str(song)])
            self.assertFalse(song.exists())

            # Verify FreeDesktop Trash info & file exist in temp XDG_DATA_HOME (Linux/POSIX)
            if sys.platform != "win32":
                trash_files_dir = Path(_TEST_XDG_DIR.name) / "Trash" / "files"
                trash_info_dir = Path(_TEST_XDG_DIR.name) / "Trash" / "info"
                self.assertTrue((trash_files_dir / "TrashMe.flac").is_file())
                self.assertTrue((trash_info_dir / "TrashMe.flac.trashinfo").is_file())


class TestHeadlessUI4ColGridAndMultiColumnCrate(unittest.TestCase):
    def test_editable_folder_4col_filters_multicolumn_crate_and_model_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ini_path = str(root / "riffle_ui.ini")
            settings = QSettings(ini_path, QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)

            # Verify folder_edit is editable and label has no '(Read-Only)'
            self.assertFalse(win.folder_edit.isReadOnly())
            self.assertEqual(win.crate_panel.save_pl_act.text(), "Save Playlist...")
            self.assertEqual(win.crate_panel.upd_pl_act.text(), "Update Playlist...")
            self.assertEqual(win.crate_panel.copy_crate_act.text(), "Copy Crate...")
            self.assertEqual(win.crate_panel.move_crate_act.text(), "Move Crate...")
            self.assertEqual(win.crate_panel.tree.columnCount(), 8)

            t_en_1 = _make_track(
                abs_path=str(root / "lib/Rock/04 Time.flac"),
                rel_path="Rock/04 Time.flac",
                title="Time",
                artist="Pink Floyd",
                album="Dark Side",
                language="English",
                year=1973,
                track_num=4,
                fmt="FLAC",
                is_lossless=True,
                is_hires=True,
                bitrate=2800,
                sample_rate=96000,
                bit_depth=24,
                duration=413,
            )
            t_bn = _make_track(
                abs_path=str(root / "lib/Bangla/01 Oniket.mp3"),
                rel_path="Bangla/01 Oniket.mp3",
                title="Oniket Prantor",
                artist="Artcell",
                album="Onno Shomoy",
                language="Bangla",
                year=2006,
                track_num=1,
                fmt="MP3",
                is_lossless=False,
                is_hires=False,
                bitrate=192,
                sample_rate=44100,
                bit_depth=0,
                duration=980,
                has_cover=False,
            )
            t_dsd = _make_track(
                abs_path=str(root / "lib/Jazz/01 So What.dsf"),
                rel_path="Jazz/01 So What.dsf",
                title="So What",
                artist="Miles Davis",
                album="Kind of Blue",
                language="",
                year=None,
                track_num=1,
                fmt="DSF",
                is_lossless=True,
                is_hires=True,
                bitrate=5645,
                sample_rate=2822400,
                bit_depth=1,
                duration=562,
                has_cover=False,
            )

            win.library_root = str(root / "lib")
            (root / "lib").mkdir(parents=True, exist_ok=True)
            win.on_scan_finished([t_en_1, t_bn, t_dsd])
            self.assertEqual(win.proxy.rowCount(), 3)

            # Test unified Audio Spec combo
            win.audio_spec_combo.setCurrentText("Lossy Only")
            self.assertEqual(win.proxy.rowCount(), 1)
            win.audio_spec_combo.setCurrentText("DSD (.dsf / .dff)")
            self.assertEqual(win.proxy.rowCount(), 1)
            win.audio_spec_combo.setCurrentText("24-bit+")
            self.assertEqual(win.proxy.rowCount(), 1)
            win.clear_filters()
            self.assertEqual(win.proxy.rowCount(), 3)

            # Add 2 songs to Multi-Column Crate and check numbering & reordering
            win.crate_panel.add_tracks([t_en_1, t_bn])
            self.assertEqual(win.crate_panel.count(), 2)
            self.assertEqual(win.crate_panel.tree.topLevelItem(0).text(0), "1")
            self.assertEqual(win.crate_panel.tree.topLevelItem(0).text(1), "Time")
            self.assertEqual(win.crate_panel.tree.topLevelItem(1).text(0), "2")
            self.assertEqual(win.crate_panel.tree.topLevelItem(1).text(1), "Oniket Prantor")

            # Move row 2 up to row 1 and verify '#' column renumbers 1, 2 automatically
            win.crate_panel.tree.topLevelItem(1).setSelected(True)
            win.crate_panel._move_selected(-1)
            self.assertEqual(win.crate_panel.tree.topLevelItem(0).text(0), "1")
            self.assertEqual(win.crate_panel.tree.topLevelItem(0).text(1), "Oniket Prantor")
            self.assertEqual(win.crate_panel.tree.topLevelItem(1).text(0), "2")
            self.assertEqual(win.crate_panel.tree.topLevelItem(1).text(1), "Time")

            # Simulate moving t_en_1 INSIDE library_root subfolder vs outside library_root
            new_inside = root / "lib" / "Prog" / "04 Time.flac"
            win._on_tracks_moved([(t_en_1.abs_path, new_inside)])
            self.assertEqual(win.model.rowCount(), 3)  # Kept & updated in-place!
            updated_rels = {t.rel_path for t in win.model.all_tracks()}
            self.assertIn("Prog/04 Time.flac", updated_rels)

            # End-to-end threaded trash_selected_tracks test (catches QThread signal races!)
            from unittest.mock import patch
            from PyQt6.QtWidgets import QMessageBox

            real_trash_file = root / "lib" / "Jazz" / "01 So What.dsf"
            real_trash_file.parent.mkdir(parents=True, exist_ok=True)
            real_trash_file.write_bytes(b"DSD_TEST_AUDIO")

            # Select the row corresponding to t_dsd in the proxy table
            for r in range(win.proxy.rowCount()):
                idx = win.proxy.index(r, 0)
                trk = win._track_from_proxy_index(idx)
                if trk and trk.abs_path == t_dsd.abs_path:
                    win.table.selectRow(r)
                    break

            with patch.object(
                QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes
            ):
                win.trash_selected_tracks()
                while win.trash_worker and win.trash_worker.isRunning():
                    app.processEvents()
                app.processEvents()

            self.assertFalse(real_trash_file.exists())
            self.assertEqual(win.model.rowCount(), 3)
            self.assertTrue(win.model.is_trashed(t_dsd.abs_path))
            self.assertEqual(win.model.trashed_count(), 1)
            dsd_src_row = [
                i for i, t in enumerate(win.model.all_tracks()) if t.abs_path == t_dsd.abs_path
            ][0]
            bg_brush = win.model.data(win.model.index(dsd_src_row, 1), Qt.ItemDataRole.BackgroundRole)
            fg_brush = win.model.data(win.model.index(dsd_src_row, 1), Qt.ItemDataRole.ForegroundRole)
            self.assertIsNotNone(bg_brush)
            self.assertGreater(bg_brush.color().red(), bg_brush.color().green())
            self.assertIsNotNone(fg_brush)
            self.assertGreater(fg_brush.color().red(), fg_brush.color().green())
            # Selecting all visible skips trashed rows for file/playlist actions
            win.table.selectAll()
            self.assertEqual(len(win.selected_tracks()), 2)
            # Rescanning clears the trashed state
            win.on_scan_finished([t_en_1, t_bn])
            self.assertEqual(win.model.trashed_count(), 0)
            self.assertEqual(win.model.rowCount(), 2)

            # Regression test: scanning long filenames & long genre/language tags
            # must NEVER widen MainWindow or raise its minimumSizeHint!
            win.resize(1100, 700)
            win.show()
            app.processEvents()
            width_before = win.width()
            min_hint_before = win.minimumSizeHint().width()

            win.scan_progress.setVisible(True)
            win.cancel_scan_btn.setVisible(True)
            win._on_scan_progress(512, 1014, "04 - " + ("Super_Long_Track_Filename_" * 12) + ".flac")
            app.processEvents()
            self.assertEqual(win.width(), width_before)
            self.assertLessEqual(win.minimumSizeHint().width(), width_before)

            long_tag_track = _make_track(
                abs_path=str(root / "lib/Long.flac"),
                rel_path="Long.flac",
                genre="Progressive Rock / " + ("Symphonic Art Rock " * 10),
                language="English / " + ("Multilingual Extended Edition " * 8),
            )
            win.on_scan_finished([t_en_1, t_bn, long_tag_track])
            app.processEvents()
            self.assertEqual(win.width(), width_before)
            self.assertEqual(win.minimumSizeHint().width(), min_hint_before)

            win.close()


class TestThumbnailAndDialogRegressions(unittest.TestCase):
    def test_always_visible_thumbnail_and_click_toggles_artwork_panel(self):
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QMouseEvent

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Lib"
            png = root / "c.png"
            qimg = QImage(300, 300, QImage.Format.Format_RGB32)
            qimg.fill(QColor(200, 80, 60))
            self.assertTrue(qimg.save(str(png), "PNG"))

            with_art = lib / "A" / "01 WithArt.wav"
            no_art = lib / "A" / "02 NoArt.wav"
            _write_silent_wav(with_art, seconds=1)
            _write_silent_wav(no_art, seconds=1)
            t_art = atomic_set_track_artwork(
                read_track_metadata(with_art, lib), prepare_artwork_payload(png), library_root=lib
            )
            t_none = read_track_metadata(no_art, lib)

            settings = QSettings(str(root / "thumb.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.on_scan_finished([t_art, t_none])
            win.show()
            app.processEvents()

            # Hide the Artwork sidebar: thumbnail must STILL update on selection change
            win.set_artwork_panel_visible(False)
            self.assertFalse(hasattr(win, "toggle_artwork_btn"))
            self.assertFalse(win.artwork_panel.isVisible())

            def select_path(p: str):
                for r in range(win.proxy.rowCount()):
                    trk = win._track_from_proxy_index(win.proxy.index(r, 0))
                    if trk and trk.abs_path == p:
                        win.table.selectRow(r)
                        return
                self.fail("row not found")

            def left_click_thumb():
                ev = QMouseEvent(
                    QEvent.Type.MouseButtonPress,
                    QPointF(10, 10),
                    QPointF(10, 10),
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier,
                )
                win.artwork_thumb.mousePressEvent(ev)
                app.processEvents()

            select_path(t_art.abs_path)
            win._artwork_timer.stop()
            win._refresh_artwork_panel()
            self.assertIsNotNone(win.artwork_thumb._orig_pixmap)
            self.assertEqual(
                (win.artwork_thumb.width(), win.artwork_thumb.height()),
                (ArtworkThumb.SIZE, ArtworkThumb.SIZE),
            )

            # Timer path (no sidebar) also schedules a refresh
            win._schedule_artwork_refresh()
            self.assertTrue(win._artwork_timer.isActive())

            # Clicking the thumbnail opens the Cover Artwork panel
            left_click_thumb()
            self.assertTrue(win._artwork_visible)
            self.assertTrue(win.artwork_panel.isVisible())
            self.assertIsNotNone(win.artwork_panel.current_payload)
            self.assertEqual(
                (win.artwork_panel.current_payload.width, win.artwork_panel.current_payload.height),
                (300, 300),
            )

            # Clicking again hides the Cover Artwork panel
            left_click_thumb()
            self.assertFalse(win._artwork_visible)
            self.assertFalse(win.artwork_panel.isVisible())

            # Track without artwork -> placeholder, AND click STILL opens Cover Artwork panel!
            select_path(t_none.abs_path)
            win._artwork_timer.stop()
            win._refresh_artwork_panel()
            self.assertIsNone(win.artwork_thumb._orig_pixmap)
            left_click_thumb()
            self.assertTrue(win._artwork_visible)
            self.assertTrue(win.artwork_panel.isVisible())
            self.assertIsNone(win.artwork_panel.current_payload)
            win.close()

    def test_playlist_dialog_radio_separator_and_remembered_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "pl.ini"), QSettings.Format.IniFormat)
            f1 = root / "lib" / "A" / "01 One.wav"
            _write_silent_wav(f1, seconds=1)
            t1 = _make_track(abs_path=str(f1), rel_path="A/01 One.wav", title="One")
            out = root / "out" / "mix.m3u8"

            d1 = PlaylistDialog("create", [t1], [t1], str(root / "lib"), settings)
            self.assertFalse(hasattr(d1, "sep_combo"))
            self.assertTrue(d1.sep_auto_rb.isChecked())
            d1.prefix_combo.setCurrentText("A:\\Music")
            d1.sep_back_rb.setChecked(True)
            d1.extinf_cb.setChecked(False)
            d1.crlf_cb.setChecked(True)
            d1.target_edit.setText(str(out))
            from unittest.mock import patch
            from PyQt6.QtWidgets import QMessageBox

            with patch.object(
                QMessageBox,
                "information",
                staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
            ):
                d1._execute()
            self.assertTrue(out.is_file())
            self.assertIn("A:\\Music\\A\\01 One.wav", out.read_text(encoding="utf-8"))

            # Re-open: every option and the last path must be restored
            d2 = PlaylistDialog("create", [t1], [t1], str(root / "lib"), settings)
            self.assertEqual(d2.prefix_combo.currentText(), "A:\\Music")
            self.assertTrue(d2.sep_back_rb.isChecked())
            self.assertFalse(d2.extinf_cb.isChecked())
            self.assertTrue(d2.crlf_cb.isChecked())
            self.assertEqual(d2.target_edit.text(), str(out))
            self.assertEqual(d2._separator_mode(), "\\")

    def test_copy_dialog_title_remembered_options_and_auto_close(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox
        from PyQt6.QtWidgets import QDialog

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "cp.ini"), QSettings.Format.IniFormat)
            src = root / "lib" / "A" / "01 One.wav"
            _write_silent_wav(src, seconds=1)
            t1 = _make_track(
                abs_path=str(src), rel_path="A/01 One.wav", title="One", size=src.stat().st_size
            )
            titles = []

            def fake_info(parent, title, text, *a, **k):
                titles.append(title)
                return QMessageBox.StandardButton.Ok

            dlg = TransferDialog([t1], settings, mode="copy")
            dlg.dest_edit.setText(str(root / "dest"))
            dlg.preserve_cb.setChecked(False)
            dlg.skip_cb.setChecked(False)
            with patch.object(QMessageBox, "information", staticmethod(fake_info)):
                dlg._start_transfer()
                for _ in range(200):
                    app.processEvents()
                    if dlg.worker and not dlg.worker.isRunning() and dlg.result() == QDialog.DialogCode.Accepted:
                        break
                    if dlg.worker:
                        dlg.worker.wait(20)
            self.assertEqual(titles, ["Copy Complete"])
            self.assertEqual(dlg.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(settings.value("copy_preserve_structure", True, type=bool), False)
            self.assertEqual(settings.value("copy_skip_existing", True, type=bool), False)

            dlg2 = TransferDialog([t1], settings, mode="copy")
            self.assertFalse(dlg2.preserve_cb.isChecked())
            self.assertFalse(dlg2.skip_cb.isChecked())


class TestEightPolishImprovementsAndHeightBug(unittest.TestCase):
    def test_column_widths_window_size_maximized_and_sidebar_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = str(Path(tmp) / "persist.ini")
            s1 = QSettings(ini, QSettings.Format.IniFormat)
            w1 = MainWindow(settings=s1)
            w1.resize(1240, 720)
            w1.show()
            app.processEvents()

            # Non-collapsible splitters: dragging to 0 must NOT hide right_sidebar or panels
            self.assertFalse(w1.splitter.childrenCollapsible())
            self.assertFalse(w1.right_sidebar.childrenCollapsible())
            self.assertFalse(w1.splitter.isCollapsible(0))
            self.assertFalse(w1.splitter.isCollapsible(1))
            self.assertFalse(w1.right_sidebar.isCollapsible(0))
            self.assertFalse(w1.right_sidebar.isCollapsible(1))
            w1.splitter.setSizes([1200, 1])
            app.processEvents()
            self.assertGreaterEqual(w1.splitter.sizes()[1], 290)

            # Set custom sidebar width & vertical split using actual splitter width
            tot_split_w = sum(w1.splitter.sizes())
            w1.splitter.setSizes([tot_split_w - 465, 465])
            w1._on_main_splitter_moved(0, 1)
            w1.right_sidebar.setSizes([280, 320])
            w1._on_right_splitter_moved(0, 1)

            # Hide both Artwork & Crate, then open Artwork -> sidebar restores last width (~465)
            w1.set_artwork_panel_visible(False)
            w1.toggle_crate_btn.setChecked(False)
            app.processEvents()
            self.assertFalse(w1.right_sidebar.isVisible())

            w1.set_artwork_panel_visible(True)
            app.processEvents()
            self.assertTrue(w1.right_sidebar.isVisible())
            self.assertAlmostEqual(w1.splitter.sizes()[1], 465, delta=15)

            w1.toggle_crate_btn.setChecked(True)
            app.processEvents()

            # Resize table & crate columns (including unhiding Composer col 11)
            w1.table.setColumnWidth(1, 285)
            w1.table.setColumnWidth(6, 112)
            w1._toggle_table_column(11, True)
            w1.table.setColumnWidth(11, 175)
            w1.crate_panel.tree.setColumnWidth(1, 185)
            w1.crate_panel.tree.setColumnWidth(2, 142)

            # Flush debounced live save WITHOUT calling close() yet (simulates terminal Ctrl+C)
            self.assertTrue(w1._ui_save_timer.isActive())
            w1._save_ui_state()

            # Maximize window and save maximized state while preserving last normal size (1240x720)
            expected_normal_w = w1._last_normal_size.width() if sys.platform == "win32" else 1240
            w1.setWindowState(w1.windowState() | Qt.WindowState.WindowMaximized)
            w1._save_ui_state()
            w1.close()

            s2 = QSettings(ini, QSettings.Format.IniFormat)
            w2 = MainWindow(settings=s2)
            self.assertTrue(w2._saved_maximized)
            self.assertEqual((w2._last_normal_size.width(), w2._last_normal_size.height()), (expected_normal_w, 720))
            self.assertEqual(w2._last_sidebar_width, 465)
            self.assertEqual(w2.table.columnWidth(1), 285)
            self.assertEqual(w2.table.columnWidth(6), 112)
            self.assertFalse(w2.table.isColumnHidden(11))
            self.assertEqual(w2.table.columnWidth(11), 175)
            self.assertEqual(w2.crate_panel.tree.columnWidth(1), 185)
            self.assertEqual(w2.crate_panel.tree.columnWidth(2), 142)
            w2.close()

    def test_full_date_in_year_column_and_same_year_upgrade(self):
        import subprocess
        from mutagen.flac import FLAC

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_src = root / "seed.wav"
            _write_silent_wav(wav_src, seconds=1)
            f_mar = root / "01 March.flac"
            f_nov = root / "02 Nov.flac"
            import shutil
            flac_bin = shutil.which("flac") or ("/usr/bin/flac" if os.path.exists("/usr/bin/flac") else None)
            ffmpeg_bin = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
            for dst in (f_mar, f_nov):
                if flac_bin:
                    subprocess.run(
                        [flac_bin, "--silent", "-o", str(dst), str(wav_src)],
                        stdin=subprocess.DEVNULL,
                        check=True,
                    )
                else:
                    subprocess.run(
                        [ffmpeg_bin, "-nostdin", "-loglevel", "error", "-y", "-i", str(wav_src), "-c:a", "flac", str(dst)],
                        stdin=subprocess.DEVNULL,
                        check=True,
                    )

            af1 = FLAC(str(f_mar))
            af1["ORIGINALYEAR"] = ["1973"]
            af1["DATE"] = ["1973-03-01"]
            af1.save()

            af2 = FLAC(str(f_nov))
            af2["DATE"] = ["1973-11-15"]
            af2.save()

            t1 = read_track_metadata(f_mar, root)
            t2 = read_track_metadata(f_nov, root)
            self.assertEqual(t1.year, 1973)
            self.assertEqual(t1.raw_date, "1973-03-01")

            win = MainWindow(settings=QSettings(str(root / "d.ini"), QSettings.Format.IniFormat))
            win.on_scan_finished([t2, t1])
            win.table.sortByColumn(6, Qt.SortOrder.AscendingOrder)
            self.assertEqual(
                win.proxy.data(win.proxy.index(0, 6), Qt.ItemDataRole.DisplayRole),
                "1973-03-01",
            )
            self.assertEqual(
                win.proxy.data(win.proxy.index(1, 6), Qt.ItemDataRole.DisplayRole),
                "1973-11-15",
            )
            win.close()

    def test_f2_language_autocomplete_all_languages_and_enter_commits(self):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        from riffle.app import _TagAutoCompleteEdit

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Lib"
            wav_path = lib / "01 Song.wav"
            _write_silent_wav(wav_path, seconds=1)
            t0 = atomic_update_track_tags(
                read_track_metadata(wav_path, lib),
                {"title": "Test Song", "language": "English"},
                library_root=lib,
            )

            win = MainWindow(settings=QSettings(str(root / "l.ini"), QSettings.Format.IniFormat))
            win.library_root = str(lib)
            win.on_scan_finished([t0])
            win.show()
            app.processEvents()

            # Even though library only has English, suggestions include Bangla, Hindi, Japanese, etc.
            suggs = win._tag_suggestions_for_column(5)
            for expected_lang in ("English", "Bangla", "Hindi", "Urdu", "Japanese", "Spanish"):
                self.assertIn(expected_lang, suggs)

            # Open F2 editor on Language column (col 5)
            lang_idx = win.proxy.index(0, 5)
            win.table.setCurrentIndex(lang_idx)
            win.table.edit(lang_idx)
            app.processEvents()

            editors = win.table.viewport().findChildren(_TagAutoCompleteEdit)
            self.assertEqual(len(editors), 1)
            ed = editors[0]

            # Type 'ba' -> popup shows Bangla at row 0
            ed.setText("ba")
            ed.textEdited.emit("ba")
            app.processEvents()
            self.assertTrue(ed.is_popup_open())
            self.assertEqual(ed._model.data(ed._model.index(0, 0)), "Bangla")

            # Type 'hi' -> popup shows Hindi at row 0, then press Enter once to select & commit
            ed.setText("hi")
            ed.textEdited.emit("hi")
            app.processEvents()
            self.assertTrue(ed.is_popup_open())
            self.assertEqual(ed._model.data(ed._model.index(0, 0)), "Hindi")

            enter_ev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Return,
                Qt.KeyboardModifier.NoModifier,
                "\r",
            )
            QApplication.sendEvent(ed, enter_ev)

            for _ in range(40):
                app.processEvents()
                if win.meta_worker and win.meta_worker.isRunning():
                    win.meta_worker.wait(50)
            app.processEvents()

            saved = read_track_metadata(wav_path, lib)
            self.assertEqual(saved.language, "Hindi")
            win.close()

    def test_artwork_warnings_and_vertical_height_never_ratchets(self):
        from PyQt6.QtGui import QPixmap
        from riffle.app import audit_artwork_warnings
        from riffle.tag_editor import ArtworkPayload

        # 1. Healthy 800x800 JPEG -> zero warnings
        good = ArtworkPayload(data=b"\xff\xd8\xff" + b"x" * 40_000, mime="image/jpeg", width=800, height=800)
        self.assertEqual(audit_artwork_warnings(good), [])

        # 2. Bad dimensions / format / size
        bad_small_rect = ArtworkPayload(data=b"x" * 10_000, mime="image/webp", width=400, height=300)
        w_list = audit_artwork_warnings(bad_small_rect)
        self.assertTrue(any("Non-standard format" in w for w in w_list))
        self.assertTrue(any("Not 1:1 square" in w for w in w_list))
        self.assertTrue(any("Low resolution" in w for w in w_list))

        bad_huge = ArtworkPayload(
            data=b"x" * (2 * 1024 * 1024 + 50_000),
            mime="image/png",
            width=3600,
            height=3600,
        )
        w_huge = audit_artwork_warnings(bad_huge)
        self.assertTrue(any("Oversized resolution" in w for w in w_huge))
        self.assertTrue(any("Large image size" in w for w in w_huge))

        # 3. UI placement of warnings + MainWindow vertical height ratchet immunity
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            win = MainWindow(settings=QSettings(str(root / "w.ini"), QSettings.Format.IniFormat))
            win.resize(1380, 860)
            win.show()
            app.processEvents()

            t_sample = _make_track(abs_path=str(root / "missing.flac"), rel_path="missing.flac", has_cover=False)

            # Missing artwork -> bottom warn_label hidden; warning shown INSIDE cover_box under No Embedded Artwork
            win.artwork_panel.update_for_selection([t_sample], t_sample, payload=None, payload_prefetched=True)
            self.assertFalse(win.artwork_panel.warn_label.isVisible())
            self.assertIn("No Embedded Artwork", win.artwork_panel.cover_box.placeholder_text())
            self.assertIn("Missing cover artwork", win.artwork_panel.cover_box.warning_text())

            # Present but inappropriate artwork -> bottom warn_label visible!
            qimg = QImage(360, 240, QImage.Format.Format_RGB32)
            qimg.fill(QColor(90, 120, 180))
            png_p = root / "rect.png"
            qimg.save(str(png_p), "PNG")
            rect_payload = prepare_artwork_payload(png_p)
            win.artwork_panel.update_for_selection(
                [t_sample], t_sample, payload=rect_payload, payload_prefetched=True
            )
            self.assertTrue(win.artwork_panel.warn_label.isVisible())
            self.assertIn("Not 1:1 square", win.artwork_panel.warn_label.full_text())
            self.assertIn("Low resolution", win.artwork_panel.warn_label.full_text())

            # Measure baseline min-height with ALL panels + More Filters + PlayerBar + StatusBar open
            win.toggle_crate_btn.setChecked(True)
            win.more_filters_btn.setChecked(True)
            win.player_bar.setVisible(True)
            win.statusBar().showMessage("Testing status message " * 10)
            app.processEvents()
            baseline_min_h = win.minimumSizeHint().height()
            self.assertLess(baseline_min_h, 710)

            # Now hide Crate, load a massive 3200x4200 portrait cover, and reopen Crate:
            # MainWindow minimumSizeHint().height() MUST NOT ratchet up by even 1 pixel!
            win.toggle_crate_btn.setChecked(False)
            app.processEvents()
            tall_img = QImage(3200, 4200, QImage.Format.Format_RGB32)
            tall_img.fill(QColor(40, 80, 120))
            win.artwork_panel.cover_box.set_cover_pixmap(QPixmap.fromImage(tall_img))
            app.processEvents()

            win.toggle_crate_btn.setChecked(True)
            app.processEvents()
            self.assertLessEqual(win.minimumSizeHint().height(), baseline_min_h)
            win.close()


class TestPlaylistPathEditor(unittest.TestCase):
    def test_detect_common_prefix_and_rewrite_playlist_entry(self):
        self.assertEqual(
            detect_common_path_prefix(
                ["/home/pavel/Music/Rock/a.flac", "/home/pavel/Music/Jazz/b.flac"]
            ),
            "/home/pavel/Music",
        )
        self.assertEqual(
            detect_common_path_prefix(["D:\\Music\\Pop\\a.mp3", "D:\\Music\\Pop\\b.mp3"]),
            "D:\\Music\\Pop",
        )
        self.assertEqual(detect_common_path_prefix(["a.flac", "b.flac"]), "")
        # Relative paths in a shared subfolder should not auto-fill Old Prefix
        self.assertEqual(detect_common_path_prefix(["Rock/a.flac", "Rock/b.flac"]), "")
        # Android/DAP FAT32/exFAT volume-ID prefixes (XXXX-XXXX/...) ARE detected
        self.assertEqual(
            detect_common_path_prefix(
                [
                    "EAFB-167A/Music/Library/Rock/a.flac",
                    "EAFB-167A/Music/Library/Jazz/b.flac",
                ]
            ),
            "EAFB-167A/Music/Library",
        )

        # Root "/" as old_prefix (strip leading slash) and as new_prefix
        self.assertEqual(
            rewrite_playlist_entry("/mnt/a.flac", "/", ""),
            ("mnt/a.flac", True),
        )
        self.assertEqual(
            rewrite_playlist_entry("/home/pavel/Music/a.flac", "/home/pavel", "/"),
            ("/Music/a.flac", True),
        )
        # Duplicate slashes still match detected prefix
        self.assertEqual(
            rewrite_playlist_entry(
                "/home/pavel//Music/Rock/a.flac", "/home/pavel/Music", "/storage/Music"
            ),
            ("/storage/Music/Rock/a.flac", True),
        )

        # Boundary safety: /home/pavel/Music must not match /home/pavel/Music2
        self.assertEqual(
            rewrite_playlist_entry(
                "/home/pavel/Music2/a.flac", "/home/pavel/Music", "/storage/Music"
            ),
            ("/home/pavel/Music2/a.flac", False),
        )
        # POSIX -> Windows backslash rewrite
        self.assertEqual(
            rewrite_playlist_entry(
                "/home/pavel/Music/Rock/a.flac", "/home/pavel/Music", "D:\\Music", "\\"
            ),
            ("D:\\Music\\Rock\\a.flac", True),
        )
        # Strip to relative
        self.assertEqual(
            rewrite_playlist_entry("/home/pavel/Music/Rock/a.flac", "/home/pavel/Music", ""),
            ("Rock/a.flac", True),
        )
        # Prepend prefix to relative
        self.assertEqual(
            rewrite_playlist_entry("Rock/a.flac", "", "/storage/9C33/Music"),
            ("/storage/9C33/Music/Rock/a.flac", True),
        )
        # Case-insensitive matching
        self.assertEqual(
            rewrite_playlist_entry(
                "d:/music/Rock/a.flac", "D:\\Music", "/mnt/music", "/", case_insensitive=True
            ),
            ("/mnt/music/Rock/a.flac", True),
        )

    def test_save_rewritten_playlist_and_headless_dialog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pl = root / "mix.m3u8"
            pl.write_text(
                "#EXTM3U\n"
                "#EXTINF:180,Artist A - Song 1\n"
                "/home/pavel/Music/Rock/a.flac\n"
                "#EXTINF:210,Artist B - Song 2\n"
                "/home/pavel/Music/Jazz/b.flac\n",
                encoding="utf-8",
                newline="\n",
            )

            info = inspect_playlist_entries(pl)
            self.assertEqual(info["entry_count"], 2)
            self.assertEqual(info["common_prefix"], "/home/pavel/Music")
            self.assertFalse(info["use_crlf"])

            settings = QSettings(str(root / "ui.ini"), QSettings.Format.IniFormat)
            dlg = PlaylistPathEditorDialog(settings)
            dlg.load_playlist(pl)
            self.assertEqual(dlg.old_prefix_edit.text(), "/home/pavel/Music")
            # Initially New Prefix is empty, so stripping /home/pavel/Music would change 2 entries
            self.assertTrue(dlg.save_btn.isEnabled())

            # Setting New Prefix == Old Prefix means 0 changes -> Save (Overwrite) disabled
            dlg.new_prefix_combo.setCurrentText("/home/pavel/Music")
            app.processEvents()
            self.assertFalse(dlg.save_btn.isEnabled())
            self.assertTrue(dlg.save_as_btn.isEnabled())

            # Toggling CRLF counts as a change -> Save (Overwrite) enabled
            dlg.crlf_cb.setChecked(True)
            app.processEvents()
            self.assertTrue(dlg.save_btn.isEnabled())
            dlg.crlf_cb.setChecked(False)
            app.processEvents()
            self.assertFalse(dlg.save_btn.isEnabled())

            dlg.new_prefix_combo.setCurrentText("/storage/SD/Music")
            app.processEvents()
            self.assertTrue(dlg.save_btn.isEnabled())
            self.assertIn("Updated: <b>2</b>", dlg.preview_stats_label.text())
            self.assertIn("NEW: /storage/SD/Music/Rock/a.flac", dlg.preview_box.toPlainText())

            # Save As to a new file with CRLF
            out_pl = root / "sd_mix.m3u8"
            stats = save_rewritten_playlist(
                source_path=pl,
                dest_path=out_pl,
                old_prefix=dlg.old_prefix_edit.text(),
                new_prefix=dlg.new_prefix_combo.currentText(),
                separator_mode="/",
                use_crlf=True,
            )
            self.assertEqual(stats["changed"], 2)
            raw_out = out_pl.read_bytes()
            self.assertIn(b"\r\n", raw_out)
            text_out = raw_out.decode("utf-8")
            self.assertIn("#EXTINF:180,Artist A - Song 1", text_out)
            self.assertIn("/storage/SD/Music/Rock/a.flac", text_out)
            self.assertIn("/storage/SD/Music/Jazz/b.flac", text_out)

            # Separate Browse / New Prefix / Save As directories (and Save As keeps source_path intact)
            dir_browse = root / "browse_dir"
            dir_new_pref = root / "new_pref_dir"
            dir_save_as = root / "save_as_dir"
            for d in (dir_browse, dir_new_pref, dir_save_as):
                d.mkdir()
            pl2 = dir_browse / "other.m3u8"
            pl2.write_text("#EXTM3U\n/custom/remembered/old/Rock/song.flac\n", encoding="utf-8")

            dlg2 = PlaylistPathEditorDialog(settings)
            dlg2.load_playlist(pl2)
            self.assertEqual(dlg2._current_old_prefix(), "/custom/remembered/old/Rock")

            from unittest.mock import patch
            with patch(
                "riffle.ui.dialogs.playlists.QFileDialog.getOpenFileName",
                return_value=(str(pl2), ""),
            ) as m_open:
                dlg2._pick_playlist_file()
                self.assertEqual(settings.value("pl_edit_browse_dir", "", type=str), str(dir_browse))
                dlg2._pick_playlist_file()
                self.assertEqual(m_open.call_args[0][2], str(dir_browse))

            with patch(
                "riffle.ui.dialogs.playlists.QFileDialog.getExistingDirectory",
                return_value=str(dir_new_pref),
            ) as m_dir:
                dlg2._pick_new_prefix_folder()
                self.assertEqual(
                    settings.value("pl_edit_new_prefix_browse_dir", "", type=str),
                    str(dir_new_pref),
                )
                dlg2._pick_new_prefix_folder()
                self.assertEqual(m_dir.call_args[0][2], str(dir_new_pref))

            out_saved = dir_save_as / "out.m3u8"
            with (
                patch(
                    "riffle.ui.dialogs.playlists.QFileDialog.getSaveFileName",
                    return_value=(str(out_saved), ""),
                ) as m_save,
                patch("riffle.ui.dialogs.playlists.QMessageBox.information"),
            ):
                dlg2._save_as()
                self.assertEqual(settings.value("pl_edit_save_as_dir", "", type=str), str(dir_save_as))
                # Save As must NOT switch source_path or clobber Browse dir
                self.assertEqual(dlg2.source_path, pl2)
                dlg2._save_as()
                self.assertEqual(Path(m_save.call_args[0][2]).parent, dir_save_as)
            self.assertEqual(settings.value("pl_edit_browse_dir", "", type=str), str(dir_browse))

            # Saved prefix takes precedence over deeper single-song subfolder on Android/DAP volume-ID playlist
            pl_dap = dir_browse / "50s.m3u8"
            pl_dap.write_text(
                "#EXTM3U\n"
                "EAFB-167A/Music/Library/Nat King Cole/Sings For Two In Love/05 - Autumn Leaves.flac\n",
                encoding="utf-8",
            )
            dlg2._remember_prefix("EAFB-167A/Music/Library")
            dlg2.load_playlist(pl_dap)
            self.assertEqual(dlg2._current_old_prefix(), "EAFB-167A/Music/Library")
            dlg2.close()

            # Verify Old & New prefix Save / Remove / Empty-option / Remembered persistence
            dlg.old_prefix_combo.setCurrentText("/home/pavel/Music")
            dlg._save_old_prefix()
            dlg.new_prefix_combo.setCurrentText("/storage/SD/Music")
            dlg._save_new_prefix()
            self.assertIn("/home/pavel/Music", dlg._load_saved_prefixes())
            self.assertIn("/storage/SD/Music", dlg._load_saved_prefixes())
            self.assertEqual(dlg.old_prefix_combo.itemText(0), dlg.EMPTY_OLD_PREFIX_LABEL)
            self.assertEqual(dlg.new_prefix_combo.itemText(0), dlg.EMPTY_NEW_PREFIX_LABEL)

            # Selecting index 0 clears text to ""
            dlg._on_old_prefix_activated(0)
            self.assertEqual(dlg._current_old_prefix(), "")
            dlg._on_new_prefix_activated(0)
            self.assertEqual(dlg._current_new_prefix(), "")

            # Persisted last-used Old & New prefixes restore in a new dialog instance
            settings.setValue("pl_edit_last_old_prefix", "/home/pavel/Music")
            settings.setValue("pl_edit_last_new_prefix", "/storage/SD/Music")
            settings.setValue("pl_last_edit_path", "")
            settings.sync()
            dlg.close()

            dlg2 = PlaylistPathEditorDialog(settings)
            self.assertEqual(dlg2._current_old_prefix(), "/home/pavel/Music")
            self.assertEqual(dlg2._current_new_prefix(), "/storage/SD/Music")
            self.assertIn("/home/pavel/Music", [dlg2.old_prefix_combo.itemText(i) for i in range(dlg2.old_prefix_combo.count())])
            self.assertIn("/storage/SD/Music", [dlg2.new_prefix_combo.itemText(i) for i in range(dlg2.new_prefix_combo.count())])

            # Remove button removes from saved list
            dlg2._remove_new_prefix()
            self.assertNotIn("/storage/SD/Music", dlg2._load_saved_prefixes())
            self.assertEqual(dlg2._current_new_prefix(), "")
            dlg2.close()


class TestV11WorkflowUpgrades(unittest.TestCase):
    def test_clear_scan_compact_bottom_bar_and_move_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "ui.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)

            self.assertEqual(win.add_crate_btn.text(), "Crate →")
            self.assertFalse(hasattr(win, "copy_files_btn"))
            self.assertFalse(hasattr(win, "move_files_btn"))
            self.assertFalse(hasattr(win, "playlist_menu_btn"))
            self.assertFalse(hasattr(win, "trash_files_btn"))
            self.assertEqual(win.actions_menu_btn.text(), "Actions")
            self.assertIsNotNone(win.actions_menu_btn.menu())
            self.assertEqual(win.copy_files_act.text(), "Copy Selected...")
            self.assertEqual(win.move_files_act.text(), "Move Selected...")
            self.assertEqual(win.create_pl_act.text(), "New Playlist...")
            self.assertEqual(win.update_pl_act.text(), "Update Playlist...")
            self.assertEqual(win.edit_pl_paths_act.text(), "Edit Playlist Path...")
            self.assertFalse(make_move_icon().isNull())
            self.assertIsNotNone(win.crate_panel.load_pl_btn.menu())

            t1 = Track(
                abs_path=str(root / "a.flac"),
                rel_path="a.flac",
                title="Song A",
                artist="Artist A",
                album_artist="Artist A",
                album="Album A",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=2020,
                raw_date="2020",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=200,
                size=10_000_000,
                has_cover=False,
            )
            win.on_scan_finished([t1])
            win.crate_panel.add_tracks([t1])
            # Default: Allow Duplicates in Crate menu action is unchecked -> skips duplicate
            self.assertFalse(win.crate_panel.allow_duplicates())
            added_skip, skipped_skip = win.crate_panel.add_tracks([t1])
            self.assertEqual((added_skip, skipped_skip), (0, 1))
            self.assertEqual(win.crate_panel.count(), 1)
            # Loading a playlist into an empty Crate preserves intentional duplicates 1-to-1
            win.crate_panel.clear_all()
            added_pl, skipped_pl = win._load_tracks_into_crate_with_prompt(
                [t1, t1], "dup.m3u8", preserve_duplicates_if_empty=True
            )
            self.assertEqual((added_pl, skipped_pl), (2, 0))
            self.assertEqual(win.crate_panel.count(), 2)
            # When Allow Duplicates is checked -> allows duplicate add
            win.crate_panel.clear_all()
            win.crate_panel.add_tracks([t1])
            win.crate_panel.allow_duplicates_act.setChecked(True)
            added_dup, skipped_dup = win.crate_panel.add_tracks([t1])
            self.assertEqual((added_dup, skipped_dup), (1, 0))
            self.assertEqual(win.model.rowCount(), 1)
            self.assertEqual(win.crate_panel.count(), 2)
            self.assertTrue(win.crate_panel.save_pl_act.isEnabled())

            win.clear_scan()
            self.assertEqual(win.model.rowCount(), 0)
            # Crate must stay intact after clearing scan
            self.assertEqual(win.crate_panel.count(), 2)
            win.close()

    def test_independent_crate_playlist_loading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_file = root / "local_song.wav"
            _write_silent_wav(wav_file, seconds=2)

            pl = root / "mixed.m3u8"
            pl.write_text(
                "#EXTM3U\n"
                "#EXTINF:2,Local Artist - Local Song\n"
                "local_song.wav\n"
                "#EXTINF:315,Artcell - Oniket Prantor\n"
                "/storage/9C33-6BBD/Music/Artcell/01 Oniket Prantor.flac\n",
                encoding="utf-8",
            )

            # Empty library_tracks -> standalone disk read + offline EXTINF entry
            tracks, disk_n, offline_n = load_playlist_tracks_standalone(pl, library_tracks=[])
            self.assertEqual(len(tracks), 2)
            self.assertEqual(disk_n, 1)
            self.assertEqual(offline_n, 1)
            self.assertEqual(Path(tracks[0].abs_path).resolve(), wav_file.resolve())
            self.assertEqual(tracks[1].artist, "Artcell")
            self.assertEqual(tracks[1].title, "Oniket Prantor")
            self.assertEqual(tracks[1].duration, 315)
            self.assertEqual(
                tracks[1].abs_path, "/storage/9C33-6BBD/Music/Artcell/01 Oniket Prantor.flac"
            )

    def test_spotify_parsing_matching_export_and_dialog(self):
        self.assertEqual(
            extract_spotify_playlist_id(
                "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc123"
            ),
            "37i9dQZF1DXcBWIGoYBM5M",
        )
        self.assertEqual(
            extract_spotify_playlist_id("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"),
            "37i9dQZF1DXcBWIGoYBM5M",
        )
        with self.assertRaises(ValueError):
            extract_spotify_playlist_id("https://example.com/not-spotify")

        embed_html = (
            '<html><script id="__NEXT_DATA__" type="application/json">'
            '{"props":{"pageProps":{"state":{"data":{"entity":{'
            '"name":"Prog Classics","trackList":['
            '{"title":"Time (2011 Remastered Version)","subtitle":"Pink Floyd","duration":413000},'
            '{"name":"So What","artists":[{"name":"Miles Davis"}],"duration":562000},'
            '{"title":"Ghost Song","subtitle":"Unknown Artist","duration":180000}'
            ']}}}}}}</script></html>'
        )
        pl_res = parse_spotify_embed_html(embed_html, "37i9dQZF1DXcBWIGoYBM5M")
        self.assertEqual(pl_res.name, "Prog Classics")
        self.assertEqual(len(pl_res.tracks), 3)
        self.assertEqual(pl_res.tracks[0].artist, "Pink Floyd")
        self.assertEqual(pl_res.tracks[1].artist, "Miles Davis")

        api_tracks = parse_spotify_api_items(
            [
                {
                    "track": {
                        "name": "Time",
                        "artists": [{"name": "Pink Floyd"}],
                        "album": {"name": "DSOTM"},
                        "duration_ms": 413000,
                    }
                }
            ]
        )
        self.assertEqual(len(api_tracks), 1)
        self.assertEqual(api_tracks[0].album, "DSOTM")

        lib = [
            Track(
                abs_path="/lib/time_mp3.mp3",
                rel_path="time_mp3.mp3",
                title="Time",
                artist="Pink Floyd",
                album_artist="Pink Floyd",
                album="DSOTM",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=1973,
                raw_date="1973",
                track_num=4,
                disc_num=1,
                fmt="MP3",
                is_lossless=False,
                is_hires=False,
                bitrate=320,
                sample_rate=44100,
                bit_depth=16,
                duration=413,
                size=10_000_000,
                has_cover=True,
            ),
            Track(
                abs_path="/lib/time_flac.flac",
                rel_path="time_flac.flac",
                title="Time",
                artist="Pink Floyd",
                album_artist="Pink Floyd",
                album="DSOTM",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=1973,
                raw_date="1973",
                track_num=4,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=True,
                bitrate=2800,
                sample_rate=96000,
                bit_depth=24,
                duration=413,
                size=140_000_000,
                has_cover=True,
            ),
            Track(
                abs_path="/lib/so_what.dsf",
                rel_path="so_what.dsf",
                title="So What",
                artist="Miles Davis",
                album_artist="Miles Davis",
                album="Kind of Blue",
                composer="",
                genre="Jazz",
                language="Instrumental",
                comment="",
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
                size=396_000_000,
                has_cover=False,
            ),
        ]
        matches = match_spotify_tracks_to_library(pl_res.tracks, lib)
        self.assertEqual(matches[0].status, "exact")
        # Lossless/hi-res FLAC should win tie-break over MP3
        self.assertEqual(matches[0].best_track.abs_path, "/lib/time_flac.flac")
        self.assertEqual(matches[1].status, "exact")
        self.assertEqual(matches[2].status, "missing")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "sp.ini"), QSettings.Format.IniFormat)
            dlg = SpotifyImportDialog(lib, settings)
            dlg.populate_results(pl_res, matches)
            self.assertEqual(len(dlg.selected_matched_tracks()), 2)
            self.assertEqual(len(dlg.missing_spotify_tracks()), 1)
            self.assertTrue(dlg.load_crate_btn.isEnabled())
            self.assertTrue(dlg.export_missing_btn.isEnabled())

            miss_txt = root / "missing.txt"
            export_missing_tracks(miss_txt, dlg.missing_spotify_tracks())
            self.assertIn("Unknown Artist - Ghost Song", miss_txt.read_text(encoding="utf-8"))
            dlg.close()

    def test_multi_step_undo_redo_crate_and_playlist_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "undo.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)

            def _mk(n: int) -> Track:
                return Track(
                    abs_path=str(root / f"s{n}.flac"),
                    rel_path=f"s{n}.flac",
                    title=f"Song {n}",
                    artist=f"Artist {n}",
                    album_artist="",
                    album="",
                    composer="",
                    genre="",
                    language="",
                    comment="",
                    year=2020,
                    raw_date="2020",
                    track_num=n,
                    disc_num=1,
                    fmt="FLAC",
                    is_lossless=True,
                    is_hires=False,
                    bitrate=900,
                    sample_rate=44100,
                    bit_depth=16,
                    duration=180,
                    size=1_000_000,
                    has_cover=False,
                )

            t1, t2 = _mk(1), _mk(2)
            win.crate_panel.add_tracks([t1, t2])
            self.assertEqual([t.title for t in win.crate_panel.tracks()], ["Song 1", "Song 2"])
            self.assertTrue(win.undo_btn.isEnabled())

            win.crate_panel.clear_all()
            self.assertEqual(win.crate_panel.count(), 0)

            # Undo Clear -> restores 2 tracks
            win.undo_last_action()
            self.assertEqual([t.title for t in win.crate_panel.tracks()], ["Song 1", "Song 2"])
            self.assertTrue(win.redo_btn.isEnabled())

            # Undo Add -> back to empty
            win.undo_last_action()
            self.assertEqual(win.crate_panel.count(), 0)

            # Redo Add -> back to 2 tracks
            win.redo_last_action()
            self.assertEqual([t.title for t in win.crate_panel.tracks()], ["Song 1", "Song 2"])

            # Playlist file overwrite undo & redo
            pl = root / "test.m3u8"
            before_b = b"/old/a.flac\n"
            after_b = b"/new/a.flac\n"
            pl.write_bytes(after_b)
            win._record_undo(
                PlaylistFileAction(
                    label="Edit Paths in test.m3u8",
                    path=pl,
                    before_bytes=before_b,
                    after_bytes=after_b,
                )
            )
            win.undo_last_action()
            self.assertEqual(pl.read_bytes(), before_b)
            win.redo_last_action()
            self.assertEqual(pl.read_bytes(), after_b)
            win.close()

    def test_playlist_overwrite_confirmation_and_loaded_crate_bypass(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "ovw.ini"), QSettings.Format.IniFormat)
            existing_pl = root / "favs.m3u8"
            existing_pl.write_text("#EXTM3U\nold_song.flac\n", encoding="utf-8")

            t1 = Track(
                abs_path=str(root / "new_song.flac"),
                rel_path="new_song.flac",
                title="New Song",
                artist="Artist",
                album_artist="",
                album="",
                composer="",
                genre="",
                language="",
                comment="",
                year=2024,
                raw_date="2024",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=180,
                size=1_000_000,
                has_cover=False,
            )

            # 1. Creating new playlist over existing file -> user clicks No -> NOT overwritten
            dlg1 = PlaylistDialog("create", [t1], [t1], str(root), settings)
            dlg1.target_edit.setText(str(existing_pl))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as q_mock:
                dlg1._execute()
                q_mock.assert_called_once()
            self.assertIn("old_song.flac", existing_pl.read_text(encoding="utf-8"))
            dlg1.close()

            # 2. User clicks Yes -> overwritten + emits file_overwritten for Undo
            overwritten_events = []
            dlg2 = PlaylistDialog("create", [t1], [t1], str(root), settings)
            dlg2.file_overwritten.connect(lambda p, b, a: overwritten_events.append((p, b, a)))
            dlg2.target_edit.setText(str(existing_pl))
            with (
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as q_mock,
                patch.object(QMessageBox, "information"),
            ):
                dlg2._execute()
                q_mock.assert_called_once()
            self.assertIn("new_song.flac", existing_pl.read_text(encoding="utf-8"))
            self.assertEqual(len(overwritten_events), 1)
            dlg2.close()

            # 3. Even when loaded_playlist_path is set, Save Playlist ("create") ALWAYS warns on overwrite
            existing_pl.write_text("#EXTM3U\nloaded_v1.flac\n", encoding="utf-8")
            dlg3 = PlaylistDialog(
                "create", [t1], [t1], str(root), settings, loaded_playlist_path=existing_pl
            )
            dlg3.target_edit.setText(str(existing_pl))
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as q_mock:
                dlg3._execute()
                q_mock.assert_called_once()
            self.assertIn("loaded_v1.flac", existing_pl.read_text(encoding="utf-8"))
            dlg3.close()

    def test_zero_scan_crate_playlist_edit_sync_update_no_prefix_doubling(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "sync.ini"), QSettings.Format.IniFormat)
            # Pre-seed stale pl_last_prefix to prove it never doubles the loaded playlist's prefix
            settings.setValue("pl_last_prefix", "/storage/9C33-6BBD/Music")

            pl = root / "sd_prog.m3u8"
            original_text = (
                "#EXTM3U\n"
                "#EXTINF:980,Artcell - Oniket Prantor\n"
                "/storage/9C33-6BBD/Music/Bangla/Artcell/01 Oniket Prantor.flac\n"
                "#EXTINF:413,Pink Floyd - Time\n"
                "/storage/9C33-6BBD/Music/Rock/Pink Floyd/04 Time.flac\n"
                "#EXTINF:286,Sakamoto - Lawrence\n"
                "/storage/9C33-6BBD/Music/Classical/Sakamoto/05 Lawrence.m4a\n"
            )
            pl.write_text(original_text, encoding="utf-8", newline="\n")

            # Standalone detection with 0 scanned tracks
            det = detect_playlist_settings(pl, [])
            self.assertEqual(det["prefix"], "/storage/9C33-6BBD/Music")

            # Load into Crate with 0 scanned tracks
            tracks, _disk_n, offline_n = load_playlist_tracks_standalone(pl, library_tracks=[])
            self.assertEqual(len(tracks), 3)
            self.assertEqual(offline_n, 3)
            # Prefix MUST be stripped from rel_path!
            self.assertEqual(tracks[0].rel_path, "Bangla/Artcell/01 Oniket Prantor.flac")
            self.assertEqual(tracks[1].rel_path, "Rock/Pink Floyd/04 Time.flac")

            # Remove middle song and swap order of remaining 2 (0 added songs!)
            edited_tracks = [tracks[2], tracks[0]]

            overwritten_events = []
            upd_dlg = PlaylistDialog(
                "update",
                edited_tracks,
                [],
                "",
                settings,
                loaded_playlist_path=pl,
                default_update_action="sync",
            )
            upd_dlg.file_overwritten.connect(lambda p, b, a: overwritten_events.append((p, b, a)))

            self.assertTrue(upd_dlg.upd_sync_rb.isChecked())
            self.assertEqual(upd_dlg.prefix_combo.currentText(), "/storage/9C33-6BBD/Music")
            self.assertTrue(upd_dlg.action_btn.isEnabled())
            self.assertIn("-1", upd_dlg.diff_label.text())

            with patch.object(QMessageBox, "information"):
                upd_dlg._execute()

            saved_text = pl.read_text(encoding="utf-8")
            self.assertNotIn("/storage/9C33-6BBD/Music/storage/", saved_text)
            path_lines = [
                ln.strip()
                for ln in saved_text.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(
                path_lines,
                [
                    "/storage/9C33-6BBD/Music/Classical/Sakamoto/05 Lawrence.m4a",
                    "/storage/9C33-6BBD/Music/Bangla/Artcell/01 Oniket Prantor.flac",
                ],
            )
            self.assertEqual(len(overwritten_events), 1)
            self.assertEqual(overwritten_events[0][1].decode("utf-8"), original_text)
            upd_dlg.close()

            # Saved pl_last_rel_to_file=True must not be clobbered by loaded_playlist_path detection
            settings.setValue("pl_last_rel_to_file", True)
            c_dlg = PlaylistDialog(
                "create", edited_tracks, [], "", settings, loaded_playlist_path=pl
            )
            self.assertTrue(c_dlg.rel_to_file_cb.isChecked())
            c_dlg.close()
            u_dlg = PlaylistDialog(
                "update",
                edited_tracks,
                [],
                "",
                settings,
                loaded_playlist_path=pl,
                default_update_action="sync",
            )
            self.assertTrue(u_dlg.rel_to_file_cb.isChecked())
            u_dlg.close()

    def test_crate_sync_preserves_existing_paths_and_applies_prefix_to_new_songs_only(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "multi_loc.ini"), QSettings.Format.IniFormat)
            pl = root / "multi.m3u8"
            pl.write_text(
                "#EXTM3U\n"
                "#EXTINF:200,Artist A - Song A\n"
                "/storage/SD1/Rock/a.flac\n"
                "#EXTINF:220,Artist B - Song B\n"
                "/storage/SD2/Jazz/b.flac\n",
                encoding="utf-8",
            )

            existing_tracks, _, _ = load_playlist_tracks_standalone(pl, library_tracks=[])
            new_track = Track(
                abs_path="/home/pavel/Music/Pop/c.flac",
                rel_path="Pop/c.flac",
                title="Song C",
                artist="Artist C",
                album_artist="Artist C",
                album="Album C",
                composer="",
                genre="Pop",
                language="English",
                comment="",
                year=2025,
                raw_date="2025",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=240,
                size=10_000_000,
                has_cover=False,
            )

            # Crate has existing songs from SD1 & SD2 + new song to be prefixed with /storage/SD3/New
            dlg = PlaylistDialog(
                "update",
                existing_tracks + [new_track],
                [new_track],
                "/home/pavel/Music",
                settings,
                loaded_playlist_path=pl,
                default_update_action="sync",
            )
            self.assertTrue(dlg.preserve_existing_cb.isChecked())
            dlg.prefix_combo.setCurrentText("/storage/SD3/New")
            app.processEvents()

            with patch.object(QMessageBox, "information"):
                dlg._execute()

            path_lines = [
                ln.strip()
                for ln in pl.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(
                path_lines,
                [
                    "/storage/SD1/Rock/a.flac",
                    "/storage/SD2/Jazz/b.flac",
                    "/storage/SD3/New/Pop/c.flac",
                ],
            )
            dlg.close()

            # Adding a second copy of an already-present song should get the new prefix (1-to-1 matching)
            dup_track = Track(
                abs_path="/home/pavel/Music/Rock/a.flac",
                rel_path="Rock/a.flac",
                title="Song A",
                artist="Artist A",
                album_artist="Artist A",
                album="Album A",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=2020,
                raw_date="2020",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=200,
                size=10_000_000,
                has_cover=False,
            )
            dlg2 = PlaylistDialog(
                "update",
                existing_tracks + [dup_track],
                [dup_track],
                "/home/pavel/Music",
                settings,
                loaded_playlist_path=pl,
                default_update_action="sync",
            )
            dlg2.prefix_combo.setCurrentText("F:")
            dlg2.sep_back_rb.setChecked(True)
            app.processEvents()
            with patch.object(QMessageBox, "information"):
                dlg2._execute()
            path_lines2 = [
                ln.strip()
                for ln in pl.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            self.assertEqual(
                path_lines2,
                [
                    "/storage/SD1/Rock/a.flac",
                    "/storage/SD2/Jazz/b.flac",
                    "F:\\Rock\\a.flac",
                ],
            )
            dlg2.close()

    def test_spotify_standalone_zero_library_user_url_and_csv(self):
        self.assertEqual(
            extract_spotify_playlist_id(
                "https://open.spotify.com/user/pavel123/playlist/37i9dQZF1DXcBWIGoYBM5M"
            ),
            "37i9dQZF1DXcBWIGoYBM5M",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_file = root / "my_spotify.csv"
            csv_file.write_text(
                "Track Name,Artist Name(s),Album Name,Duration (ms)\n"
                "Oniket Prantor,Artcell,Oniket Prantor,980000\n"
                "Time,Pink Floyd,Dark Side of the Moon,413000\n",
                encoding="utf-8",
            )
            pl_res = parse_spotify_csv(csv_file)
            self.assertEqual(pl_res.name, "my_spotify")
            self.assertEqual(len(pl_res.tracks), 2)
            self.assertEqual(pl_res.tracks[0].duration_sec, 980)

            # With 0 scanned tracks, no fake placeholder entries are allowed in Crate / .m3u8
            settings = QSettings(str(root / "sp0.ini"), QSettings.Format.IniFormat)
            dlg = SpotifyImportDialog([], settings)
            matches = match_spotify_tracks_to_library(pl_res.tracks, [])
            dlg.populate_results(pl_res, matches)
            self.assertFalse(dlg.load_crate_btn.isEnabled())
            self.assertFalse(dlg.save_pl_btn.isEnabled())
            self.assertTrue(dlg.export_missing_btn.isEnabled())
            self.assertEqual(dlg.selected_matched_tracks(), [])
            self.assertEqual(len(dlg.missing_spotify_tracks()), 2)
            dlg.close()

    def test_drag_and_drop_files_and_folders_into_main_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "track_one.wav"
            _write_silent_wav(f1, seconds=1)
            sub = root / "AlbumFolder"
            sub.mkdir()
            f2 = sub / "track_two.wav"
            _write_silent_wav(f2, seconds=2)
            ignored = root / "notes.txt"
            ignored.write_text("not audio", encoding="utf-8")

            items = collect_audio_files_from_paths([f1, sub, ignored])
            collected_paths = {p.resolve() for p, _ in items}
            self.assertEqual(collected_paths, {f1.resolve(), f2.resolve()})

            settings = QSettings(str(root / "dnd.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            self.assertTrue(win.table.acceptDrops())

            win.on_files_dropped_to_table([f1, sub, ignored])
            self.assertIsNotNone(win.drop_worker)
            win.drop_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model.rowCount(), 2)

            # Dropping the same file again deduplicates cleanly
            win.on_files_dropped_to_table([f1])
            win.drop_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model.rowCount(), 2)

            # Dropping into main list is undoable and redoable
            win.undo_last_action()
            self.assertEqual(win.model.rowCount(), 0)
            win.redo_last_action()
            self.assertEqual(win.model.rowCount(), 2)

            # Main table supports dragging tracks directly into The Crate (append & insert)
            self.assertTrue(win.table.dragEnabled())
            first_idx = win.proxy.index(0, 1)
            self.assertTrue(bool(win.proxy.flags(first_idx) & Qt.ItemFlag.ItemIsDragEnabled))
            win._on_tracks_dropped_to_crate([str(f1.resolve()), str(f2.resolve())], -1)
            self.assertEqual(win.crate_panel.count(), 2)
            # Duplicate drop is skipped while Allow duplicates is unchecked
            win._on_tracks_dropped_to_crate([str(f2.resolve())], 0)
            self.assertEqual(win.crate_panel.count(), 2)
            # Enabling Allow duplicates inserts f2 at row 0
            win.crate_panel.allow_duplicates_act.setChecked(True)
            win._on_tracks_dropped_to_crate([str(f2.resolve())], 0)
            self.assertEqual(win.crate_panel.count(), 3)
            self.assertEqual(
                Path(win.crate_panel.tracks()[0].abs_path).resolve(), f2.resolve()
            )
            # Dropping into Crate is undoable
            win.undo_last_action()
            self.assertEqual(win.crate_panel.count(), 2)

            # Crate has toggleable Path column (col 7) showing abs_path
            self.assertEqual(win.crate_panel.COLUMNS[7], "Path")
            self.assertTrue(win.crate_panel.tree.isColumnHidden(7))
            win.crate_panel._toggle_crate_column(7, True)
            self.assertFalse(win.crate_panel.tree.isColumnHidden(7))
            self.assertEqual(
                Path(win.crate_panel.tree.topLevelItem(0).text(7)).resolve(), f1.resolve()
            )

            # Main table columns are rearrangable and persist across restarts
            hdr = win.table.horizontalHeader()
            self.assertTrue(hdr.sectionsMovable())
            orig_vis = hdr.visualIndex(2)  # Artist column
            hdr.moveSection(orig_vis, 1)
            self.assertEqual(hdr.visualIndex(2), 1)
            win._save_ui_state()
            win.close()

            win2 = MainWindow(settings=settings)
            self.assertTrue(win2.table.horizontalHeader().sectionsMovable())
            self.assertEqual(win2.table.horizontalHeader().visualIndex(2), 1)
            win2.close()

    def test_year_date_tag_edit_undo_redo_preserves_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "dated_song.wav"
            _write_silent_wav(f1, seconds=1)
            trk0 = read_track_metadata(f1, root)
            self.assertIsNotNone(trk0)
            trk = atomic_update_track_tags(trk0, {"date": "2021-05-14"}, root)
            self.assertEqual(trk.raw_date, "2021-05-14")
            self.assertEqual(trk.year, 2021)

            settings = QSettings(str(root / "undo_date.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.model.set_tracks([trk])
            app.processEvents()

            year_idx = win.model.index(0, 6)
            self.assertEqual(
                win.model.data(year_idx, Qt.ItemDataRole.DisplayRole), "2021-05-14"
            )

            # Edit Year/Date cell via the main table tag-edit handler
            win._on_tag_edit_requested(0, "Year", "date", "2024")
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(
                win.model.data(win.model.index(0, 6), Qt.ItemDataRole.DisplayRole),
                "2024",
            )
            disk_after_edit = read_track_metadata(f1, root)
            self.assertEqual(disk_after_edit.raw_date, "2024")
            self.assertEqual(disk_after_edit.year, 2024)

            # Undo must restore the previous full date instead of emptying the Year cell
            win.undo_last_action()
            self.assertIsNotNone(win._undo_meta_worker)
            win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(
                win.model.data(win.model.index(0, 6), Qt.ItemDataRole.DisplayRole),
                "2021-05-14",
            )
            disk_after_undo = read_track_metadata(f1, root)
            self.assertEqual(disk_after_undo.raw_date, "2021-05-14")
            self.assertEqual(disk_after_undo.year, 2021)

            # Redo must reapply the edited year
            win.redo_last_action()
            self.assertIsNotNone(win._undo_meta_worker)
            win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(
                win.model.data(win.model.index(0, 6), Qt.ItemDataRole.DisplayRole),
                "2024",
            )
            disk_after_redo = read_track_metadata(f1, root)
            self.assertEqual(disk_after_redo.raw_date, "2024")
            self.assertEqual(disk_after_redo.year, 2024)
            win.close()

    def test_remove_selected_from_main_list_undo_redo_and_files_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            tracks = []
            for idx in range(3):
                p = root / f"song_{idx + 1}.wav"
                _write_silent_wav(p, seconds=1)
                files.append(p)
                t = read_track_metadata(p, root)
                self.assertIsNotNone(t)
                tracks.append(t)

            settings = QSettings(str(root / "rem_list.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.model.set_tracks(list(tracks))
            win.crate_panel.add_tracks(list(tracks))
            app.processEvents()

            # Verify both Delete (remove from list) and Ctrl+Del (trash) shortcuts exist on table
            from PyQt6.QtGui import QKeySequence, QShortcut

            table_shortcuts = {
                sc.key().toString(): sc.context()
                for sc in win.table.findChildren(QShortcut)
            }
            self.assertIn(QKeySequence(Qt.Key.Key_Delete).toString(), table_shortcuts)
            self.assertEqual(
                table_shortcuts[QKeySequence(Qt.Key.Key_Delete).toString()],
                Qt.ShortcutContext.WidgetShortcut,
            )
            self.assertIn(QKeySequence("Ctrl+Del").toString(), table_shortcuts)
            self.assertEqual(
                table_shortcuts[QKeySequence("Ctrl+Del").toString()],
                Qt.ShortcutContext.WidgetShortcut,
            )

            # Select rows 0 and 1 and remove from list only
            sel_model = win.table.selectionModel()
            sel_model.clearSelection()
            for r in (0, 1):
                sel_model.select(
                    win.proxy.index(r, 0),
                    sel_model.SelectionFlag.Select | sel_model.SelectionFlag.Rows,
                )
            win.remove_selected_from_list()
            app.processEvents()

            self.assertEqual(win.model.rowCount(), 1)
            self.assertEqual(win.proxy.rowCount(), 1)
            # Files on disk and The Crate remain untouched
            for p in files:
                self.assertTrue(p.exists())
            self.assertEqual(win.crate_panel.count(), 3)
            # Selection advances cleanly to the remaining row
            self.assertEqual(len(win.selected_tracks()), 1)

            # Undo restores removed items; Redo removes them again
            win.undo_last_action()
            app.processEvents()
            self.assertEqual(win.model.rowCount(), 3)

            win.redo_last_action()
            app.processEvents()
            self.assertEqual(win.model.rowCount(), 1)
            win.close()

    def test_paste_artwork_from_clipboard_image_and_file_url_with_undo(self):
        from PyQt6.QtCore import QMimeData, QUrl
        from PyQt6.QtGui import QColor, QImage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_path = root / "paste_art.wav"
            _write_silent_wav(wav_path, seconds=1)
            trk = read_track_metadata(wav_path, root)
            self.assertIsNotNone(trk)
            self.assertFalse(trk.has_cover)

            settings = QSettings(str(root / "paste_art.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.show()
            win.set_artwork_panel_visible(True)
            app.processEvents()
            self.assertFalse(win.artwork_panel.paste_btn.isEnabled())

            win.model.set_tracks([trk])
            win.table.selectRow(0)
            win._refresh_artwork_panel()
            app.processEvents()
            self.assertTrue(win.artwork_panel.paste_btn.isEnabled())

            # 1. Paste a QImage directly from clipboard
            img = QImage(32, 32, QImage.Format.Format_RGB32)
            img.fill(QColor("#2266aa"))
            clipboard = app.clipboard()
            clipboard.setImage(img)

            win.paste_artwork_from_clipboard()
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()

            disk1 = read_track_metadata(wav_path, root)
            self.assertTrue(disk1.has_cover)
            self.assertIsNotNone(win.artwork_panel.current_payload)
            self.assertEqual(win.artwork_panel.current_payload.width, 32)

            # Undo removes pasted artwork; Redo restores it
            win.undo_last_action()
            self.assertIsNotNone(win._undo_meta_worker)
            win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertFalse(read_track_metadata(wav_path, root).has_cover)

            win.redo_last_action()
            self.assertIsNotNone(win._undo_meta_worker)
            win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertTrue(read_track_metadata(wav_path, root).has_cover)

            # 2. Paste a copied local image file URL from clipboard
            img_file = root / "cover_copy.png"
            img2 = QImage(48, 48, QImage.Format.Format_RGB32)
            img2.fill(QColor("#aa4422"))
            self.assertTrue(img2.save(str(img_file), "PNG"))

            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(img_file))])
            clipboard.setMimeData(mime)

            win.paste_artwork_from_clipboard()
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()

            self.assertIsNotNone(win.artwork_panel.current_payload)
            self.assertEqual(win.artwork_panel.current_payload.width, 48)
            self.assertEqual(win.artwork_panel.current_payload.height, 48)

            # 3. Verify Ctrl+V works when ArtworkPanel is open (and still pastes text in QLineEdit)
            img3 = QImage(64, 64, QImage.Format.Format_RGB32)
            img3.fill(QColor("#22aa44"))
            clipboard.setImage(img3)
            win.artwork_panel.setFocus()
            app.processEvents()
            win._on_paste_shortcut()
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.artwork_panel.current_payload.width, 64)

            # Ctrl+V in a search QLineEdit pastes text instead of artwork
            clipboard.setText("hello-query")
            win.artist_edit.clear()
            win.artist_edit.setFocus()
            app.processEvents()
            win._on_paste_shortcut()
            app.processEvents()
            self.assertEqual(win.artist_edit.text(), "hello-query")
            win.close()

    def test_reveal_file_in_file_manager_uses_dbus_and_fallbacks(self):
        from unittest.mock import MagicMock, patch
        from riffle.file_ops import reveal_file_in_file_manager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio_file = root / "Don't Stop (Live).wav"
            _write_silent_wav(audio_file, seconds=1)

            # 1. Linux primary path: freedesktop FileManager1.ShowItems via gdbus
            ok_proc = MagicMock(returncode=0)
            with (
                patch("riffle.file_ops.sys.platform", "linux"),
                patch("riffle.file_ops.shutil.which", side_effect=lambda cmd: "/usr/bin/gdbus" if cmd == "gdbus" else None),
                patch("riffle.file_ops.subprocess.run", return_value=ok_proc) as mock_run,
            ):
                self.assertTrue(reveal_file_in_file_manager(audio_file))
                args = mock_run.call_args[0][0]
                self.assertEqual(args[0], "/usr/bin/gdbus")
                self.assertIn("org.freedesktop.FileManager1.ShowItems", args)
                uri_arg = args[-2]
                self.assertTrue(uri_arg.startswith("['file://"))
                self.assertIn("Don%27t%20Stop%20%28Live%29.wav", uri_arg.replace("(", "%28").replace(")", "%29"))

            # 2. Fallback to dolphin --select when gdbus fails
            fail_proc = MagicMock(returncode=1)
            with (
                patch("riffle.file_ops.sys.platform", "linux"),
                patch(
                    "riffle.file_ops.shutil.which",
                    side_effect=lambda cmd: f"/usr/bin/{cmd}" if cmd in {"gdbus", "dolphin"} else None,
                ),
                patch("riffle.file_ops.subprocess.run", return_value=fail_proc),
                patch("riffle.file_ops.subprocess.Popen") as mock_popen,
            ):
                self.assertTrue(reveal_file_in_file_manager(audio_file))
                popen_args = mock_popen.call_args[0][0]
                self.assertEqual(popen_args, ["/usr/bin/dolphin", "--select", str(audio_file.resolve())])

            # 3. Returns False when neither gdbus nor file manager CLI is available
            with (
                patch("riffle.file_ops.sys.platform", "linux"),
                patch("riffle.file_ops.shutil.which", return_value=None),
            ):
                self.assertFalse(reveal_file_in_file_manager(audio_file))

    def test_organizer_pattern_evaluation_puddletag_compat(self):
        from riffle.organizer import evaluate_pattern

        trk = Track(
            abs_path="/tmp/incoming/raw_track.flac",
            rel_path="raw_track.flac",
            title="Back In Black",
            artist="AC/DC",
            album_artist="AC/DC",
            album="Back In Black: Remastered",
            composer="",
            genre="Hard Rock",
            language="English",
            comment="",
            year=1980,
            raw_date="1980-07-25",
            track_num=6,
            disc_num=1,
            fmt="FLAC",
            is_lossless=True,
            is_hires=False,
            bitrate=1000,
            sample_rate=44100,
            bit_depth=16,
            duration=255,
            size=20_000_000,
            has_cover=True,
        )

        # 1. Exact Puddletag absolute formula
        ev_abs = evaluate_pattern(
            "/home/pavel/Music/Library/%artist%/%album%/$num(%track%,2) - %title% - %artist%",
            trk,
            base_dir="/ignored",
        )
        self.assertTrue(ev_abs.is_absolute)
        self.assertEqual(ev_abs.missing_tags, [])
        self.assertEqual(
            ev_abs.dst,
            Path(
                "/home/pavel/Music/Library/AC_DC/Back In Black_ Remastered/06 - Back In Black - AC_DC.flac"
            ),
        )

        # 2. Two-box relative formula + base_dir
        ev_rel = evaluate_pattern(
            "$if2(%albumartist%,%artist%)/%year% - %album%/$num(%track%,2) - $lower(%title%)",
            trk,
            base_dir="/music/lib",
        )
        self.assertFalse(ev_rel.is_absolute)
        self.assertEqual(ev_rel.missing_tags, [])
        self.assertEqual(
            ev_rel.dst,
            Path("/music/lib/AC_DC/1980 - Back In Black_ Remastered/06 - back in black.flac"),
        )

        # 3. Optional [...] suppresses missing tag; required tag outside [...] reports missing
        trk_missing = dataclasses.replace(trk, track_num=None, album="")
        ev_opt = evaluate_pattern(
            "%artist%/[$num(%track%,2) - ]%title%",
            trk_missing,
            base_dir="/music/lib",
        )
        self.assertEqual(ev_opt.missing_tags, [])
        self.assertEqual(ev_opt.dst, Path("/music/lib/AC_DC/Back In Black.flac"))

        ev_req = evaluate_pattern(
            "%artist%/%album%/$num(%track%,2) - %title%",
            trk_missing,
            base_dir="/music/lib",
        )
        self.assertEqual(ev_req.missing_tags, ["album", "track"])

    def test_organizer_plan_conflicts_and_companions(self):
        from riffle.organizer import build_organize_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "staging" / "alb1"
            src_dir.mkdir(parents=True)
            f1 = src_dir / "a.wav"
            f2 = src_dir / "b.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)
            cover = src_dir / "cover.jpg"
            cover.write_bytes(b"\xff\xd8\xff\xe0jpg")
            lrc = src_dir / "a.lrc"
            lrc.write_text("[00:00.00]Hello\n", encoding="utf-8")

            def _mk_trk(path: Path, title: str, track_num: int | None, album: str = "Album A") -> Track:
                return Track(
                    abs_path=str(path),
                    rel_path=path.name,
                    title=title,
                    artist="Artist X",
                    album_artist="Artist X",
                    album=album,
                    composer="",
                    genre="Rock",
                    language="English",
                    comment="",
                    year=2022,
                    raw_date="2022",
                    track_num=track_num,
                    disc_num=1,
                    fmt="WAV",
                    is_lossless=True,
                    is_hires=False,
                    bitrate=1411,
                    sample_rate=44100,
                    bit_depth=16,
                    duration=1,
                    size=path.stat().st_size,
                    has_cover=False,
                )

            lib_dir = root / "library"
            t1 = _mk_trk(f1, "Same Title", 1)
            t2 = _mk_trk(f2, "Same Title", 1)  # Duplicate target!

            # Conflict policy = skip
            plan_skip = build_organize_plan(
                [t1, t2],
                base_dir=lib_dir,
                pattern="%artist%/%album%/$num(%track%,2) - %title%",
                collision_policy="skip",
                move_companions=True,
            )
            self.assertEqual(plan_skip.items[0].status, "move")
            self.assertEqual(plan_skip.items[1].status, "conflict")
            self.assertTrue(plan_skip.has_warnings)
            # Because t2 is NOT moving, an audio file remains in src_dir -> companions must NOT move
            self.assertEqual(plan_skip.companions, [])

            # Conflict policy = rename -> both move to same destination -> companions ARE planned
            plan_ren = build_organize_plan(
                [t1, t2],
                base_dir=lib_dir,
                pattern="%artist%/%album%/$num(%track%,2) - %title%",
                collision_policy="rename",
                move_companions=True,
            )
            self.assertFalse(plan_ren.has_warnings)
            self.assertEqual(plan_ren.items[0].status, "move")
            self.assertEqual(plan_ren.items[1].status, "move")
            self.assertTrue(str(plan_ren.items[1].dst).endswith("01 - Same Title (1).wav"))
            self.assertEqual(sorted(c.src.name for c in plan_ren.companions), ["a.lrc", "cover.jpg"])

    def test_organizer_worker_move_companions_and_strict_empty_prune(self):
        from riffle.organizer import OrganizeWorker, build_organize_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            lib_dir = root / "library"
            lib_dir.mkdir()

            # Folder 1: audio + companion cover.jpg -> after moving, both OldAlbum and OldArtist should be pruned
            alb1 = staging / "OldArtist" / "OldAlbum"
            alb1.mkdir(parents=True)
            f1 = alb1 / "raw1.wav"
            _write_silent_wav(f1, seconds=1)
            (alb1 / "cover.jpg").write_bytes(b"cover-bytes")

            # Folder 2: audio + non-companion unknown file keep.bin -> folder is NOT empty so must stay!
            alb2 = staging / "KeepArtist" / "KeepAlbum"
            alb2.mkdir(parents=True)
            f2 = alb2 / "raw2.wav"
            _write_silent_wav(f2, seconds=1)
            keep_file = alb2 / "keep.bin"
            keep_file.write_bytes(b"important")

            def _mk(path: Path, artist: str, album: str, title: str, num: int) -> Track:
                return Track(
                    abs_path=str(path),
                    rel_path=path.name,
                    title=title,
                    artist=artist,
                    album_artist=artist,
                    album=album,
                    composer="",
                    genre="",
                    language="",
                    comment="",
                    year=2021,
                    raw_date="2021",
                    track_num=num,
                    disc_num=1,
                    fmt="WAV",
                    is_lossless=True,
                    is_hires=False,
                    bitrate=1411,
                    sample_rate=44100,
                    bit_depth=16,
                    duration=1,
                    size=path.stat().st_size,
                    has_cover=False,
                )

            t1 = _mk(f1, "Pink Floyd", "Animals", "Dogs", 2)
            t2 = _mk(f2, "Miles Davis", "Bitches Brew", "Pharaoh's Dance", 1)

            plan = build_organize_plan(
                [t1, t2],
                base_dir=lib_dir,
                pattern="%artist%/%album%/$num(%track%,2) - %title% - %artist%",
                mode="move",
                move_companions=True,
            )
            results = []
            worker = OrganizeWorker(
                plan=plan,
                mode="move",
                prune_empty=True,
                protected_roots=[staging, lib_dir],
            )
            worker.finished_organize.connect(results.append)
            worker.run()  # synchronous in test thread

            self.assertEqual(len(results), 1)
            res = results[0]
            self.assertEqual(res.succeeded, 2)
            self.assertEqual(res.failed, 0)
            self.assertTrue(
                (lib_dir / "Pink Floyd" / "Animals" / "02 - Dogs - Pink Floyd.wav").is_file()
            )
            self.assertTrue((lib_dir / "Pink Floyd" / "Animals" / "cover.jpg").is_file())
            self.assertTrue(
                (
                    lib_dir / "Miles Davis" / "Bitches Brew" / "01 - Pharaoh's Dance - Miles Davis.wav"
                ).is_file()
            )

            # Empty nested folders pruned, protected staging root preserved
            self.assertFalse(alb1.exists())
            self.assertFalse((staging / "OldArtist").exists())
            self.assertTrue(staging.is_dir())

            # Non-empty folder with keep.bin MUST NOT be deleted
            self.assertTrue(alb2.is_dir())
            self.assertTrue(keep_file.is_file())

    def test_tag_to_file_quick_mode_and_undo_redo_headless(self):
        from unittest.mock import patch
        from riffle.app import TagToFileDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            lib_dir = root / "library"
            alb_dir = staging / "Unsorted"
            alb_dir.mkdir(parents=True)
            lib_dir.mkdir()

            f1 = alb_dir / "track01.wav"
            _write_silent_wav(f1, seconds=1)
            cover = alb_dir / "cover.jpg"
            cover.write_bytes(b"art")

            trk = Track(
                abs_path=str(f1.resolve()),
                rel_path="Unsorted/track01.wav",
                title="Time",
                artist="Pink Floyd",
                album_artist="Pink Floyd",
                album="DSOTM",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=1973,
                raw_date="1973",
                track_num=4,
                disc_num=1,
                fmt="WAV",
                is_lossless=True,
                is_hires=False,
                bitrate=1411,
                sample_rate=44100,
                bit_depth=16,
                duration=1,
                size=f1.stat().st_size,
                has_cover=False,
            )

            settings = QSettings(str(root / "org.ini"), QSettings.Format.IniFormat)
            settings.setValue("organize_base_dir", str(lib_dir))
            settings.setValue(
                "organize_pattern", "%artist%/%album%/$num(%track%,2) - %title% - %artist%"
            )

            win = MainWindow(settings=settings)
            win.library_root = str(staging)
            win.model.set_tracks([trk])
            win.crate_panel.add_tracks([trk])
            win.undo_manager.clear()
            win._refresh_undo_buttons()
            win.table.selectRow(0)

            # 1. Quick Tag -> File shows destination confirmation with bold base path and runs cleanly
            from PyQt6.QtWidgets import QMessageBox
            quick_texts: list[str] = []

            def _fake_quick_exec(box_self):
                quick_texts.append(box_self.text())
                for b in box_self.buttons():
                    if b.text() == "Proceed":
                        box_self._clicked_override = b
                        break
                return 0

            with (
                patch.object(win, "open_tag_to_file_dialog") as mock_open,
                patch.object(QMessageBox, "exec", new=_fake_quick_exec),
                patch.object(
                    QMessageBox,
                    "clickedButton",
                    new=lambda b_self: getattr(b_self, "_clicked_override", None),
                ),
            ):
                # Trigger via button click (emits False) to ensure Qt clicked(bool) never bypasses confirm
                win.tag_to_file_btn.click()
                mock_open.assert_not_called()
                self.assertEqual(len(quick_texts), 1)
                self.assertIn(str(lib_dir), quick_texts[0])
                self.assertIsNotNone(win.organize_worker)
                win.organize_worker.wait(5000)
                app.processEvents()

            expected_dst = (
                lib_dir / "Pink Floyd" / "DSOTM" / "04 - Time - Pink Floyd.wav"
            ).resolve()
            self.assertTrue(expected_dst.is_file())
            self.assertTrue((lib_dir / "Pink Floyd" / "DSOTM" / "cover.jpg").is_file())
            self.assertFalse(alb_dir.exists())  # empty folder pruned

            # Track stays in main table & Crate with updated path
            self.assertEqual(len(win.model.active_tracks()), 1)
            self.assertEqual(win.model.active_tracks()[0].abs_path, str(expected_dst))
            self.assertEqual(win.crate_panel.tracks()[0].abs_path, str(expected_dst))
            self.assertTrue(win.undo_btn.isEnabled())

            # 2. Undo moves track & companion back and prunes newly created empty folders
            win.undo_last_action()
            if win._undo_organize_worker is not None:
                win._undo_organize_worker.wait(5000)
            app.processEvents()
            self.assertTrue(f1.is_file())
            self.assertTrue(cover.is_file())
            self.assertFalse(expected_dst.exists())
            self.assertFalse((lib_dir / "Pink Floyd").exists())
            self.assertEqual(win.model.active_tracks()[0].abs_path, str(f1.resolve()))

            # 3. Redo moves track & companion forward again
            win.redo_last_action()
            if win._undo_organize_worker is not None:
                win._undo_organize_worker.wait(5000)
            app.processEvents()
            self.assertTrue(expected_dst.is_file())
            self.assertTrue((lib_dir / "Pink Floyd" / "DSOTM" / "cover.jpg").is_file())
            self.assertFalse(alb_dir.exists())

            # 4. Quick Tag -> File with missing tag pauses and opens Preview dialog with warning banner
            missing_trk = dataclasses.replace(win.model.active_tracks()[0], album="")
            win.model.set_tracks([missing_trk])
            win.table.selectRow(0)
            with patch.object(win, "open_tag_to_file_dialog") as mock_open:
                win.run_quick_tag_to_file()
                mock_open.assert_called_once()
                banner = mock_open.call_args.kwargs.get("warning_banner", "")
                self.assertIn("missing tag", banner.lower())

            # 5. TagToFileDialog preview shows Missing Tag row unchecked
            dlg = TagToFileDialog(
                tracks=[missing_trk],
                settings=settings,
                library_root=str(staging),
                warning_banner="Missing tag warning",
            )
            self.assertEqual(dlg.preview_table.rowCount(), 1)
            self.assertEqual(dlg.preview_table.item(0, 1).text(), "Missing Tag")
            self.assertFalse(dlg.apply_btn.isEnabled())
            dlg.close()
            win.close()

    def test_edit_artist_then_tag_to_file_rapid_double_undo_and_redo(self):
        from riffle.scanner import read_track_metadata
        from riffle.tag_editor import atomic_update_track_tags

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Library"
            alb = lib / "OldArtist" / "MyAlbum"
            alb.mkdir(parents=True)
            f = alb / "01 - Song - OldArtist.wav"
            _write_silent_wav(f, seconds=1)

            trk = read_track_metadata(f, lib)
            trk = atomic_update_track_tags(
                trk,
                {"artist": "OldArtist", "album": "MyAlbum", "title": "Song", "track_num": "1"},
                lib,
            )

            settings = QSettings(str(root / "rapid_undo.ini"), QSettings.Format.IniFormat)
            settings.setValue("organize_base_dir", str(lib))
            settings.setValue(
                "organize_pattern", "%artist%/%album%/$num(%track%,2) - %title% - %artist%"
            )

            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.model.set_tracks([trk])
            win.table.selectRow(0)

            # 1. Edit Artist -> NewArtist
            win._start_metadata_write([trk], "Edit Artist", tag_changes={"artist": "NewArtist"})
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model.active_tracks()[0].artist, "NewArtist")

            # 2. Run Quick Tag -> File (moves file to NewArtist/MyAlbum/01 - Song - NewArtist.wav)
            win.table.selectRow(0)
            win.run_quick_tag_to_file(confirm=False)
            win.organize_worker.wait(5000)
            app.processEvents()
            moved_path = (lib / "NewArtist" / "MyAlbum" / "01 - Song - NewArtist.wav").resolve()
            self.assertTrue(moved_path.is_file())
            self.assertEqual(win.model.active_tracks()[0].abs_path, str(moved_path))

            # 3. Rapid double Undo (without waiting between 1st and 2nd Undo)
            win.undo_last_action()
            win.undo_last_action()
            # Drain both background workers
            for _ in range(20):
                if win._undo_organize_worker is not None:
                    win._undo_organize_worker.wait(5000)
                if win._undo_meta_worker is not None:
                    win._undo_meta_worker.wait(5000)
                app.processEvents()
                if not win._is_undo_worker_busy() and not win._pending_undo_ops:
                    break

            self.assertTrue(f.is_file())
            self.assertFalse(moved_path.exists())
            self.assertEqual(win.model.active_tracks()[0].abs_path, str(f.resolve()))
            self.assertEqual(win.model.active_tracks()[0].artist, "OldArtist")

            # 4. Rapid double Redo -> restores NewArtist tag AND moved path
            win.redo_last_action()
            win.redo_last_action()
            for _ in range(20):
                if win._undo_meta_worker is not None:
                    win._undo_meta_worker.wait(5000)
                if win._undo_organize_worker is not None:
                    win._undo_organize_worker.wait(5000)
                app.processEvents()
                if not win._is_undo_worker_busy() and not win._pending_undo_ops:
                    break

            self.assertTrue(moved_path.is_file())
            self.assertEqual(win.model.active_tracks()[0].abs_path, str(moved_path))
            self.assertEqual(win.model.active_tracks()[0].artist, "NewArtist")
            win.close()

    def test_custom_google_search_query_dialog_and_presets(self):
        from unittest.mock import patch
        from PyQt6.QtGui import QDesktopServices
        from riffle.app import (
            GoogleSearchDialog,
            build_custom_google_query,
            build_web_lookup_url,
        )

        trk = Track(
            abs_path="/lib/Pink Floyd/DSOTM/04 - Time.flac",
            rel_path="Pink Floyd/DSOTM/04 - Time.flac",
            title="Time",
            artist="Pink Floyd",
            album_artist="Pink Floyd",
            album="The Dark Side of the Moon",
            composer="Roger Waters",
            genre="Progressive Rock",
            language="English",
            comment="",
            year=1973,
            raw_date="1973-03-01",
            track_num=4,
            disc_num=1,
            fmt="FLAC",
            is_lossless=True,
            is_hires=False,
            bitrate=950,
            sample_rate=44100,
            bit_depth=16,
            duration=413,
            size=40_000_000,
            has_cover=True,
        )

        # 1. Custom %tag% + free text evaluation
        self.assertEqual(
            build_custom_google_query(trk, "%artist% - %title% lyrics %year%"),
            "Pink Floyd - Time lyrics 1973",
        )
        # Missing tag cleans up dangling '-' separator
        trk_no_album = dataclasses.replace(trk, album="")
        self.assertEqual(
            build_custom_google_query(trk_no_album, "%artist% - %album% full release date"),
            "Pink Floyd full release date",
        )
        url = build_web_lookup_url(trk, "google", custom_template="%artist% - %title% lyrics")
        self.assertIn("google.com/search", url.toString())
        self.assertIn("Pink+Floyd+-+Time+lyrics", url.toString())

        # 2. Dialog preview, tag-chip insertion, preset save, and QSettings persistence
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "gsearch.ini"), QSettings.Format.IniFormat)
            dlg = GoogleSearchDialog(settings=settings, sample_track=trk)
            self.assertIn("Pink Floyd - The Dark Side of the Moon full release date", dlg.preview_label.text())

            dlg.template_edit.setText("")
            dlg._insert_token("%artist%")
            dlg.template_edit.insert(" - ")
            dlg._insert_token("%title%")
            dlg.template_edit.insert(" official video")
            self.assertIn("Pink Floyd - Time official video", dlg.preview_label.text())

            dlg._finish("search_and_save")
            self.assertEqual(dlg.chosen_action, "search_and_save")
            self.assertEqual(
                settings.value("google_search_template", "", type=str),
                "%artist% - %title% official video",
            )
            dlg.close()

            # 3. MainWindow.lookup_track_on_web uses saved active template and preset override
            win = MainWindow(settings=settings)
            opened_urls = []
            with patch.object(QDesktopServices, "openUrl", side_effect=lambda u: opened_urls.append(u.toString()) or True):
                win.lookup_track_on_web(trk, "google")
                win.lookup_track_on_web(trk, "google", custom_template="%composer% %title% chords")
            self.assertEqual(len(opened_urls), 2)
            self.assertIn("Pink+Floyd+-+Time+official+video", opened_urls[0])
            self.assertIn("Roger+Waters+Time+chords", opened_urls[1])
            win.close()

    def test_organizer_safety_long_utf8_leading_dot_and_symlink_conflict(self):
        from riffle.organizer import (
            build_organize_plan,
            evaluate_pattern,
            safe_copy_file,
            safe_move_file,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "in.wav"
            _write_silent_wav(src, seconds=1)

            # 1. Very long multi-byte UTF-8 title + leading-dot artist
            long_title = "গান_" + ("অ" * 120)  # 360+ UTF-8 bytes
            trk = Track(
                abs_path=str(src),
                rel_path="in.wav",
                title=long_title,
                artist="..HiddenArtist..",
                album_artist="..HiddenArtist..",
                album=".SecretAlbum",
                composer="",
                genre="",
                language="",
                comment="",
                year=2025,
                raw_date="2025",
                track_num=1,
                disc_num=1,
                fmt="WAV",
                is_lossless=True,
                is_hires=False,
                bitrate=1411,
                sample_rate=44100,
                bit_depth=16,
                duration=1,
                size=src.stat().st_size,
                has_cover=False,
            )
            ev = evaluate_pattern("%artist%/%album%/%title%", trk, base_dir=root / "lib")
            self.assertIsNotNone(ev.dst)
            assert ev.dst is not None
            # Leading dots stripped (no hidden dirs/files)
            self.assertEqual(ev.dst.parent.parent.name, "HiddenArtist")
            self.assertEqual(ev.dst.parent.name, "SecretAlbum")
            # Filename stays safely under 255-byte filesystem limit
            self.assertLessEqual(len(ev.dst.name.encode("utf-8")), 240)
            self.assertTrue(ev.dst.name.endswith(".wav"))

            # 2. Broken symlink at destination must be treated as conflict, never overwritten
            dst_dir = root / "lib" / "HiddenArtist" / "SecretAlbum"
            dst_dir.mkdir(parents=True)
            broken_link = ev.dst
            try:
                broken_link.symlink_to(root / "nonexistent_target.wav")
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    return
                raise
            plan = build_organize_plan(
                [trk],
                base_dir=root / "lib",
                pattern="%artist%/%album%/%title%",
                collision_policy="skip",
            )
            self.assertEqual(plan.items[0].status, "conflict")
            with self.assertRaises(FileExistsError):
                safe_move_file(src, broken_link)
            with self.assertRaises(FileExistsError):
                safe_copy_file(src, broken_link)

    def test_direct_paste_text_into_selected_tag_cell_and_no_artwork_conflict(self):
        from riffle.scanner import read_track_metadata
        from riffle.tag_editor import atomic_update_track_tags

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "song.wav"
            _write_silent_wav(f, seconds=1)
            trk = read_track_metadata(f, root)
            trk = atomic_update_track_tags(
                trk, {"artist": "Original Artist", "title": "Song"}, root
            )

            settings = QSettings(str(root / "paste_cell.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.model.set_tracks([trk])
            win.show()
            app.processEvents()

            # 1. Select Artist cell (col 2) without pressing F2, put text in clipboard, press Ctrl+V
            artist_idx = win.proxy.index(0, 2)
            win.table.setCurrentIndex(artist_idx)
            win.table.setFocus()
            QApplication.clipboard().setText("Pasted Artist\n")
            win._on_paste_shortcut()
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model.active_tracks()[0].artist, "Pasted Artist")

            # Undo restores Original Artist
            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model.active_tracks()[0].artist, "Original Artist")

            # 2. Read-only column (Format, col 7) ignores text paste
            fmt_idx = win.proxy.index(0, 7)
            win.table.setCurrentIndex(fmt_idx)
            QApplication.clipboard().setText("SHOULD_NOT_WRITE")
            self.assertFalse(win.paste_text_into_current_tag_cell())

            # 3. Image in clipboard still pastes Cover Artwork even when Artist cell is selected
            win.table.setCurrentIndex(artist_idx)
            img = QImage(32, 32, QImage.Format.Format_RGB32)
            img.fill(QColor(20, 120, 200))
            QApplication.clipboard().setImage(img)
            win._on_paste_shortcut()
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertTrue(win.model.active_tracks()[0].has_cover)
            self.assertEqual(win.model.active_tracks()[0].artist, "Original Artist")
            win.close()

    def test_table_smart_drag_multiselect_and_drag_to_crate(self):
        from unittest.mock import patch
        from PyQt6.QtCore import QEvent, QPointF
        from PyQt6.QtGui import QMouseEvent

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tracks = [
                Track(
                    abs_path=str(root / f"s{i}.flac"),
                    rel_path=f"s{i}.flac",
                    title=f"Song {i}",
                    artist="Artist",
                    album_artist="Artist",
                    album="Album",
                    composer="",
                    genre="Rock",
                    language="English",
                    comment="",
                    year=2024,
                    raw_date="2024",
                    track_num=i + 1,
                    disc_num=1,
                    fmt="FLAC",
                    is_lossless=True,
                    is_hires=False,
                    bitrate=900,
                    sample_rate=44100,
                    bit_depth=16,
                    duration=180,
                    size=1_000_000,
                    has_cover=False,
                )
                for i in range(5)
            ]
            settings = QSettings(str(root / "drag.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.model.set_tracks(tracks)
            win.resize(1100, 600)
            win.show()
            app.processEvents()

            def _row_center(row: int) -> QPointF:
                rect = win.table.visualRect(win.proxy.index(row, 1))
                return QPointF(rect.center())

            def _mouse(ev_type, pos: QPointF, buttons):
                return QMouseEvent(
                    ev_type,
                    pos,
                    pos,
                    Qt.MouseButton.LeftButton if ev_type != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                    buttons,
                    Qt.KeyboardModifier.NoModifier,
                )

            expected_0_to_3 = [
                win.model.track_at(win.proxy.mapToSource(win.proxy.index(r, 0)).row()).title
                for r in range(4)
            ]
            expected_row2 = win.model.track_at(
                win.proxy.mapToSource(win.proxy.index(2, 0)).row()
            ).title

            # 1. Press & drag from unselected row 0 down to row 3 -> sweep-selects rows 0..3, does NOT start Crate drag
            p0 = _row_center(0)
            p3 = _row_center(3)
            with patch.object(win.table, "startDrag") as mock_drag:
                win.table.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, p0, Qt.MouseButton.LeftButton))
                win.table.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, p3, Qt.MouseButton.LeftButton))
                win.table.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, p3, Qt.MouseButton.NoButton))
                mock_drag.assert_not_called()
            self.assertEqual([t.title for t in win.selected_tracks()], expected_0_to_3)

            # 2. Press & drag on already-selected row 1 past drag distance -> calls startDrag with all 4 selected
            p1 = _row_center(1)
            p1_far = QPointF(p1.x() + 60, p1.y())
            with patch.object(win.table, "startDrag") as mock_drag:
                win.table.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, p1, Qt.MouseButton.LeftButton))
                win.table.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, p1_far, Qt.MouseButton.LeftButton))
                win.table.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, p1_far, Qt.MouseButton.NoButton))
                mock_drag.assert_called_once()
            self.assertEqual(len(win.selected_tracks()), 4)

            # 3. Plain click & release (no drag) on already-selected row 2 -> collapses selection to row 2
            p2 = _row_center(2)
            with patch.object(win.table, "startDrag") as mock_drag:
                win.table.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, p2, Qt.MouseButton.LeftButton))
                win.table.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, p2, Qt.MouseButton.NoButton))
                mock_drag.assert_not_called()
            self.assertEqual([t.title for t in win.selected_tracks()], [expected_row2])

            # 4. Double-clicking an editable tag cell (Title col 1) opens inline editor (like F2)
            from PyQt6.QtWidgets import QAbstractItemView
            win.table.mouseDoubleClickEvent(_mouse(QEvent.Type.MouseButtonDblClick, p2, Qt.MouseButton.LeftButton))
            app.processEvents()
            self.assertEqual(win.table.state(), QAbstractItemView.State.EditingState)
            win.close()

    def test_audit_edited_this_session_filter_cell_highlight_undo_and_move(self):
        from riffle.scanner import read_track_metadata
        from riffle.tag_editor import atomic_update_track_tags, prepare_artwork_payload_from_image

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Library"
            alb = lib / "OldArtist" / "Album1"
            alb.mkdir(parents=True)
            f1 = alb / "01 - One.wav"
            f2 = alb / "02 - Two.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)

            t1 = atomic_update_track_tags(
                read_track_metadata(f1, lib),
                {"artist": "OldArtist", "album": "Album1", "title": "One", "track_num": "1"},
                lib,
            )
            t2 = atomic_update_track_tags(
                read_track_metadata(f2, lib),
                {"artist": "OtherArtist", "album": "Album1", "title": "Two", "track_num": "2"},
                lib,
            )

            settings = QSettings(str(root / "audit_sess.ini"), QSettings.Format.IniFormat)
            settings.setValue("organize_base_dir", str(lib))
            settings.setValue("organize_pattern", "%artist%/%album%/$num(%track%,2) - %title%")

            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.model.set_tracks([t1, t2])
            win.apply_filters()

            # Initially Edited This Session returns 0 tracks
            win.audit_combo.setCurrentText("Edited This Session")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 0)

            # Edit Artist on t1 -> t1 appears in Edited This Session with cell highlight + tooltip
            win.audit_combo.setCurrentText("ALL")
            win.apply_filters()
            win._start_metadata_write([t1], "Edit Artist", tag_changes={"artist": "NewArtist"})
            win.meta_worker.wait(5000)
            app.processEvents()

            win.audit_combo.setCurrentText("Edited This Session")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(win._track_from_proxy_index(win.proxy.index(0, 0)).title, "One")

            # Artist cell (col 2) has background highlight and Was/Now tooltip (non-bold); Title cell (col 1) does not
            art_idx = win.proxy.index(0, 2)
            title_idx = win.proxy.index(0, 1)
            self.assertIsNotNone(win.proxy.data(art_idx, Qt.ItemDataRole.BackgroundRole))
            self.assertIsNone(win.proxy.data(art_idx, Qt.ItemDataRole.FontRole))
            tip = win.proxy.data(art_idx, Qt.ItemDataRole.ToolTipRole)
            self.assertIn('Was: "OldArtist"', tip)
            self.assertIn('Now: "NewArtist"', tip)
            self.assertIsNone(win.proxy.data(title_idx, Qt.ItemDataRole.BackgroundRole))

            # Move t1 via Tag -> File -> stays in Edited This Session under new path!
            win.table.selectRow(0)
            win.run_quick_tag_to_file(confirm=False)
            win.organize_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertIn("NewArtist", win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path)
            self.assertIsNotNone(win.proxy.data(win.proxy.index(0, 2), Qt.ItemDataRole.BackgroundRole))

            # Undo Tag -> File, then Undo Edit Artist -> t1 drops out of Edited This Session
            win.undo_last_action()
            win.undo_last_action()
            for _ in range(20):
                if win._undo_organize_worker is not None:
                    win._undo_organize_worker.wait(5000)
                if win._undo_meta_worker is not None:
                    win._undo_meta_worker.wait(5000)
                app.processEvents()
                if not win._is_undo_worker_busy() and not win._pending_undo_ops:
                    break
            self.assertEqual(win.proxy.rowCount(), 0)

            # Redo Edit Artist -> t1 reappears in Edited This Session
            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)

            # Cover Artwork edit on t2 must NOT add t2 to Edited This Session
            img = QImage(16, 16, QImage.Format.Format_RGB32)
            img.fill(QColor(80, 140, 220))
            payload = prepare_artwork_payload_from_image(img)
            win._start_metadata_write(
                [t2], "Set Cover Artwork", artwork_mode="set", artwork_payload=payload
            )
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertFalse(win.model.is_session_edited(t2.abs_path))

            # Re-scanning the SAME folder keeps session edit markers; scanning a DIFFERENT folder clears them (Undo stays intact)
            win._last_scanned_root = lib.resolve()
            win.folder_edit.setText(str(lib))
            win.start_scan()
            win.scan_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)

            other_dir = root / "OtherLibrary"
            other_dir.mkdir()
            win.folder_edit.setText(str(other_dir))
            win.start_scan()
            win.scan_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.model._session_edits, {})
            self.assertTrue(win.undo_manager.can_undo())
            win.close()

    def test_all_tags_inspector_edit_add_delete_binary_protection_and_undo(self):
        from riffle.app import AllTagsDialog
        from riffle.scanner import read_track_metadata
        from riffle.tag_editor import (
            atomic_set_track_artwork,
            atomic_update_track_tags,
            prepare_artwork_payload_from_image,
            read_all_track_tags,
            validate_new_tag_key,
        )

        # 1. Tag name validation across containers & binary key protection
        self.assertEqual(validate_new_tag_key("PUBLISHER", "id3")[:2], (True, "TPUB"))
        self.assertEqual(validate_new_tag_key("CUSTOM_TAG", "id3")[:2], (True, "TXXX:CUSTOM_TAG"))
        self.assertEqual(validate_new_tag_key("publisher", "vorbis")[:2], (True, "PUBLISHER"))
        self.assertEqual(
            validate_new_tag_key("LABEL", "mp4")[:2], (True, "----:com.apple.iTunes:LABEL")
        )
        self.assertFalse(validate_new_tag_key("APIC", "id3")[0])
        self.assertFalse(validate_new_tag_key("covr", "mp4")[0])
        self.assertFalse(validate_new_tag_key("METADATA_BLOCK_PICTURE", "vorbis")[0])
        self.assertFalse(validate_new_tag_key("BAD=KEY", "vorbis")[0])

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "sample.wav"
            _write_silent_wav(f, seconds=1)

            trk = read_track_metadata(f, root)
            trk = atomic_update_track_tags(
                trk,
                {"title": "Original Title", "artist": "Original Artist", "genre": "Jazz"},
                root,
            )
            img = QImage(24, 24, QImage.Format.Format_RGB32)
            img.fill(QColor(30, 150, 90))
            trk = atomic_set_track_artwork(trk, prepare_artwork_payload_from_image(img), root)

            # 2. read_all_track_tags exposes text tags as editable and APIC cover art as read-only
            c_lbl, c_kind, entries = read_all_track_tags(f)
            self.assertEqual(c_kind, "id3")
            by_key = {e.key: e for e in entries}
            self.assertTrue(by_key["TIT2"].editable)
            self.assertEqual(by_key["TIT2"].value, "Original Title")
            apic_entries = [e for e in entries if e.key.startswith("APIC")]
            self.assertEqual(len(apic_entries), 1)
            self.assertFalse(apic_entries[0].editable)

            # 3. AllTagsDialog: edit TIT2, add TPUB, delete TCON -> atomic save + cover intact
            settings = QSettings(str(root / "alltags.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.model.set_tracks([trk])

            dlg = AllTagsDialog(
                track=trk,
                library_root=root,
                before_start_cb=win._release_player_if_affected,
                on_saved_cb=win._on_all_tags_saved,
                parent=win,
            )
            # Edit Title
            tit2_row = next(i for i, r in enumerate(dlg._rows) if r["key"] == "TIT2")
            dlg.tags_table.item(tit2_row, 1).setText("Updated Title")
            # Delete Genre (TCON)
            tcon_row = next(i for i, r in enumerate(dlg._rows) if r["key"] == "TCON")
            dlg.tags_table.selectRow(tcon_row)
            dlg._toggle_delete_selected()
            # Add Publisher (TPUB)
            dlg.add_tag_entry("TPUB", "Blue Note Records")
            self.assertTrue(dlg.save_btn.isEnabled())
            dlg._save_changes()
            dlg.close()

            # Verify on disk & in MainWindow model
            _, _, after_entries = read_all_track_tags(f)
            after_map = {e.key: e for e in after_entries}
            self.assertEqual(after_map["TIT2"].value, "Updated Title")
            self.assertEqual(after_map["TPUB"].value, "Blue Note Records")
            self.assertNotIn("TCON", after_map)
            self.assertTrue(any(e.key.startswith("APIC") for e in after_entries))
            self.assertEqual(win.model.active_tracks()[0].title, "Updated Title")
            self.assertTrue(win.model.active_tracks()[0].has_cover)

            # 4. Undo restores Original Title & Jazz genre and removes TPUB
            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            _, _, undo_entries = read_all_track_tags(f)
            undo_map = {e.key: e for e in undo_entries}
            self.assertEqual(undo_map["TIT2"].value, "Original Title")
            self.assertEqual(undo_map["TCON"].value, "Jazz")
            self.assertNotIn("TPUB", undo_map)

            # 5. Redo reapplies Updated Title, TPUB, and deleted TCON
            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            _, _, redo_entries = read_all_track_tags(f)
            redo_map = {e.key: e for e in redo_entries}
            self.assertEqual(redo_map["TIT2"].value, "Updated Title")
            self.assertEqual(redo_map["TPUB"].value, "Blue Note Records")
            self.assertNotIn("TCON", redo_map)

            # 6. Prev / Next navigation between multiple tracks in AllTagsDialog
            f2 = root / "sample2.wav"
            _write_silent_wav(f2, seconds=1)
            trk2 = atomic_update_track_tags(
                read_track_metadata(f2, root), {"title": "Second Song"}, root
            )
            nav_dlg = AllTagsDialog(
                track=win.model.active_tracks()[0],
                library_root=root,
                track_list=[win.model.active_tracks()[0], trk2],
                current_index=0,
                parent=win,
            )
            self.assertFalse(nav_dlg.prev_btn.isEnabled())
            self.assertTrue(nav_dlg.next_btn.isEnabled())
            self.assertEqual(nav_dlg.pos_lbl.text(), "1 / 2")
            self.assertTrue(nav_dlg.step_track(1))
            self.assertEqual(nav_dlg.pos_lbl.text(), "2 / 2")
            self.assertTrue(nav_dlg.prev_btn.isEnabled())
            self.assertFalse(nav_dlg.next_btn.isEnabled())
            self.assertEqual(nav_dlg.track.title, "Second Song")
            self.assertTrue(nav_dlg.step_track(-1))
            self.assertEqual(nav_dlg.pos_lbl.text(), "1 / 2")
            nav_dlg.close()

            # 7. Searchable ShortcutCheatsheetDialog (grouped tree + intuitive search)
            from riffle.app import ShortcutCheatsheetDialog
            cs = ShortcutCheatsheetDialog(parent=win)
            self.assertGreaterEqual(cs.tree.topLevelItemCount(), 4)
            total_children = sum(
                cs.tree.topLevelItem(i).childCount()
                for i in range(cs.tree.topLevelItemCount())
            )
            self.assertGreaterEqual(total_children, 15)

            def _visible_shortcut_children():
                out = []
                cats = 0
                for i in range(cs.tree.topLevelItemCount()):
                    cat_item = cs.tree.topLevelItem(i)
                    if not cat_item.isHidden():
                        cats += 1
                    for j in range(cat_item.childCount()):
                        ch = cat_item.child(j)
                        if not ch.isHidden():
                            out.append(ch)
                return cats, out

            # Exact single-letter key combo shouldn't false-match Ctrl+Delete
            cs.search_edit.setText("Ctrl+E")
            vc, visible_children = _visible_shortcut_children()
            self.assertEqual(vc, 1)
            self.assertEqual(len(visible_children), 1)
            self.assertIn("All Tags", visible_children[0].text(1))

            # Multi-word cross-field query
            cs.search_edit.setText("seek 5")
            _, vis = _visible_shortcut_children()
            self.assertEqual(len(vis), 1)
            self.assertIn("5 seconds", vis[0].text(1))

            # Key alias + space-separated combo
            cs.search_edit.setText("control shift f")
            _, vis = _visible_shortcut_children()
            self.assertEqual(len(vis), 1)
            self.assertEqual(vis[0].text(0), "Ctrl+Shift+F")

            # Intent synonym keywords
            cs.search_edit.setText("broom")
            _, vis = _visible_shortcut_children()
            self.assertEqual(len(vis), 1)
            self.assertEqual(vis[0].text(0), "Ctrl+Shift+K")

            cs.search_edit.setText("loudness")
            _, vis = _visible_shortcut_children()
            self.assertEqual(len(vis), 1)
            self.assertEqual(vis[0].text(0), "Ctrl+Shift+R")

            # Empty-state hint
            cs.search_edit.setText("zzzznotfound")
            vc, vis = _visible_shortcut_children()
            self.assertEqual(vc, 0)
            self.assertEqual(len(vis), 0)
            self.assertIn("0 of", cs.count_label.text())
            cs.close()
            win.close()

    def test_replaygain_peak_columns_sorting_and_audit_filters(self):
        from mutagen.id3 import RVA2, TXXX
        from mutagen.wave import WAVE
        from riffle.scanner import _TagReader

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. WAV with ID3 TXXX ReplayGain tags
            f_txxx = root / "txxx.wav"
            _write_silent_wav(f_txxx, seconds=1)
            w1 = WAVE(f_txxx)
            w1.add_tags()
            w1.tags.add(TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=["-10.50 dB"]))
            w1.tags.add(TXXX(encoding=3, desc="REPLAYGAIN_TRACK_PEAK", text=["0.988525"]))
            w1.tags.add(TXXX(encoding=3, desc="REPLAYGAIN_ALBUM_GAIN", text=["-8.20 dB"]))
            w1.tags.add(TXXX(encoding=3, desc="REPLAYGAIN_ALBUM_PEAK", text=["1.000000"]))
            w1.save()

            # 2. WAV with ID3 RVA2 fallback
            f_rva = root / "rva2.wav"
            _write_silent_wav(f_rva, seconds=1)
            w2 = WAVE(f_rva)
            w2.add_tags()
            w2.tags.add(RVA2(desc="track", channel=1, gain=-3.25, peak=0.75))
            w2.tags.add(RVA2(desc="album", channel=1, gain=1.50, peak=0.90))
            w2.save()

            # 3. Untagged WAV (no ReplayGain)
            f_none = root / "plain.wav"
            _write_silent_wav(f_none, seconds=1)

            t1 = read_track_metadata(f_txxx, root)
            t2 = read_track_metadata(f_rva, root)
            t3 = read_track_metadata(f_none, root)

            self.assertEqual(t1.rg_track_gain, "-10.50 dB")
            self.assertEqual(t1.rg_track_peak, "0.988525")
            self.assertEqual(t1.rg_album_gain, "-8.20 dB")
            self.assertEqual(t1.rg_album_peak, "1.000000")

            self.assertEqual(t2.rg_track_gain, "-3.25 dB")
            self.assertEqual(t2.rg_track_peak, "0.750000")
            self.assertEqual(t2.rg_album_gain, "+1.50 dB")
            self.assertAlmostEqual(float(t2.rg_album_peak), 0.90, places=4)

            self.assertEqual(t3.rg_track_gain, "")
            self.assertEqual(t3.rg_album_peak, "")

            # 4. Opus R128_TRACK_GAIN / R128_ALBUM_GAIN fallback via _TagReader (RFC 7845: -23 LUFS + 5 dB = -18 LUFS)
            class _FakeAudio:
                tags = {"R128_TRACK_GAIN": ["-512"], "R128_ALBUM_GAIN": ["256"]}
            tg, tp, ag, ap = _TagReader(_FakeAudio()).get_replaygain(".opus")
            self.assertEqual(tg, "+3.00 dB")
            self.assertEqual(ag, "+6.00 dB")
            self.assertEqual(tp, "")
            self.assertEqual(ap, "")

            # 5. Headless MainWindow: default hidden + existing-user migration
            #    Also verify a stale 18-column header state does not break hit-testing / resizing / moving cols 18..21
            from PyQt6.QtGui import QStandardItemModel
            from PyQt6.QtWidgets import QTableView
            old_tv = QTableView()
            old_tv.setModel(QStandardItemModel(1, 18))
            old_hdr = old_tv.horizontalHeader()
            old_hdr.setSectionsMovable(True)
            old_hdr.moveSection(17, 10)
            stale_18_state = old_hdr.saveState()

            win = MainWindow()
            win.settings = QSettings(str(root / "ui.ini"), QSettings.Format.IniFormat)
            win.settings.setValue("table_header_state_v2", stale_18_state)
            win.settings.setValue("table_hidden_cols_v2", "11,12,13,14,15,16")
            win.settings.setValue("rg_cols_default_hidden_v1", False)
            win._restore_ui_state()
            for col in (18, 19, 20, 21):
                self.assertTrue(win.table.isColumnHidden(col))

            # Unhide Track Gain (18) and Track Peak (19) and verify interactive hit-testing & moving
            win._toggle_table_column(18, True)
            win._toggle_table_column(19, True)
            win.resize(1600, 600)
            win.show()
            app.processEvents()
            hdr = win.table.horizontalHeader()
            pos_18 = hdr.sectionViewportPosition(18)
            self.assertEqual(hdr.logicalIndexAt(pos_18 + 10), 18)
            hdr.resizeSection(18, 132)
            self.assertEqual(win.table.columnWidth(18), 132)
            old_vis_18 = hdr.visualIndex(18)
            hdr.moveSection(old_vis_18, 2)
            self.assertEqual(hdr.visualIndex(18), 2)

            win.model.set_tracks([t3, t2, t1])
            app.processEvents()

            # Check DisplayRole & ToolTipRole on t1
            src_row_t1 = 2
            self.assertEqual(
                win.model.data(win.model.index(src_row_t1, 18), Qt.ItemDataRole.DisplayRole),
                "-10.50 dB",
            )
            self.assertEqual(
                win.model.data(win.model.index(src_row_t1, 19), Qt.ItemDataRole.DisplayRole),
                "0.988525",
            )
            tip = win.model.data(win.model.index(src_row_t1, 18), Qt.ItemDataRole.ToolTipRole)
            self.assertIn("Track Gain: -10.50 dB", tip)
            self.assertIn("Album Peak: 1.000000", tip)

            # 6. Numeric sorting on Track Gain (col 18): -10.50 < -3.25 < ""
            win.proxy.sort(18, Qt.SortOrder.AscendingOrder)
            app.processEvents()
            ordered_gains = [
                win.proxy.data(win.proxy.index(r, 18), Qt.ItemDataRole.DisplayRole)
                for r in range(win.proxy.rowCount())
            ]
            self.assertEqual(ordered_gains, ["-10.50 dB", "-3.25 dB", ""])

            # 7. Audit filters: Missing ReplayGain & Has ReplayGain
            win.audit_combo.setCurrentText("Missing ReplayGain")
            win.apply_filters()
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(
                win.proxy.data(win.proxy.index(0, 1), Qt.ItemDataRole.DisplayRole),
                "plain",
            )

            win.audit_combo.setCurrentText("Has ReplayGain")
            win.apply_filters()
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 2)
            win.close()

    def test_replaygain_scanner_dialog_atomic_write_remove_and_undo(self):
        import math
        import struct
        import wave
        from mutagen.id3 import RVA2
        from mutagen.wave import WAVE
        from riffle.app import ReplayGainDialog
        from riffle.replaygain import (
            detect_rg_engine,
            group_tracks_for_scan,
            parse_ffmpeg_ebur128,
        )

        def _write_tone_wav(path: Path, amp: int, freq: float = 440.0):
            with wave.open(str(path), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                frames = bytearray()
                for i in range(44100):
                    s = int(amp * math.sin(2.0 * math.pi * freq * i / 44100.0))
                    frames += struct.pack("<hh", s, s)
                wf.writeframes(frames)

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            alb1_dir = root / "AlbumOne"
            alb2_dir = root / "AlbumTwo"
            alb1_dir.mkdir()
            alb2_dir.mkdir()

            f1 = alb1_dir / "loud.wav"
            f2 = alb1_dir / "quiet.wav"
            f3 = alb2_dir / "other.wav"
            _write_tone_wav(f1, amp=24000, freq=440.0)
            _write_tone_wav(f2, amp=6000, freq=660.0)
            _write_tone_wav(f3, amp=12000, freq=520.0)

            t1 = atomic_update_track_tags(
                read_track_metadata(f1, root),
                {"title": "Loud", "artist": "Band A", "album": "LP 1"},
                root,
            )
            t2 = atomic_update_track_tags(
                read_track_metadata(f2, root),
                {"title": "Quiet", "artist": "Band A", "album": "LP 1"},
                root,
            )
            t3 = atomic_update_track_tags(
                read_track_metadata(f3, root),
                {"title": "Other", "artist": "Band B", "album": "LP 2"},
                root,
            )

            # 1. Verify all 4 grouping modes
            self.assertEqual(len(group_tracks_for_scan([t1, t2, t3], "track")), 3)
            self.assertEqual(len(group_tracks_for_scan([t1, t2, t3], "single_album")), 1)
            self.assertEqual(len(group_tracks_for_scan([t1, t2, t3], "albums_by_tags")), 2)
            self.assertEqual(len(group_tracks_for_scan([t1, t2, t3], "albums_by_folders")), 2)

            # 2. Verify ffmpeg fallback parser
            sample_stderr = (
                "  Integrated loudness:\n"
                "    I:         -14.2 LUFS\n"
                "  Sample peak:\n"
                "    Peak:       -6.0 dBFS\n"
            )
            lufs, peak = parse_ffmpeg_ebur128(sample_stderr)
            self.assertAlmostEqual(lufs, -14.2, places=2)
            self.assertAlmostEqual(peak, 10.0 ** (-6.0 / 20.0), places=4)

            # 3. Real scan via ReplayGainDialog (requires rsgain or ffmpeg)
            self.assertTrue(detect_rg_engine() in {"rsgain", "ffmpeg"})
            settings = QSettings(str(root / "rg.ini"), QSettings.Format.IniFormat)
            dlg = ReplayGainDialog(tracks=[t1, t2], settings=settings)
            idx_single = dlg.mode_combo.findData("single_album")
            dlg.mode_combo.setCurrentIndex(idx_single)
            dlg.start_scan()
            # Table must stay populated in place when scanning starts (never wiped to 0 rows)
            self.assertEqual(dlg.table.rowCount(), 2)
            self.assertEqual(dlg.table.item(0, 2).text(), "Pending...")
            self.assertEqual(dlg.table.item(1, 2).text(), "Pending...")
            if dlg.scan_worker is not None:
                dlg.scan_worker.wait(10000)
            app.processEvents()

            self.assertTrue(dlg.apply_btn.isEnabled())
            self.assertEqual(dlg.table.rowCount(), 2)
            self.assertEqual(dlg.table.item(0, 2).text(), "OK")
            self.assertEqual(dlg.table.item(1, 2).text(), "OK")
            self.assertEqual(dlg.table.item(0, 3).text(), dlg.results[0].track_gain)
            self.assertEqual(dlg.table.item(1, 5).text(), dlg.results[1].album_gain)
            self.assertEqual(len(dlg.results), 2)
            self.assertEqual(dlg.results[0].status, "OK")
            self.assertEqual(dlg.results[1].status, "OK")
            # Both tracks share the same album gain & peak, while track gains differ
            self.assertEqual(dlg.results[0].album_gain, dlg.results[1].album_gain)
            self.assertEqual(dlg.results[0].album_peak, dlg.results[1].album_peak)
            self.assertNotEqual(dlg.results[0].track_gain, dlg.results[1].track_gain)

            dlg._on_apply_tags()
            changes = dict(dlg.per_file_changes)
            dlg.close()

            # 4. Atomic write via MainWindow + verify columns + Ctrl+Z Undo & Ctrl+Y Redo
            win = MainWindow()
            win.library_root = str(root)
            win.model.set_tracks([t1, t2])
            win._start_metadata_write(
                tracks=[t1, t2],
                label="Saving ReplayGain Tags",
                per_file_tag_changes=changes,
            )
            if win.meta_worker is not None:
                win.meta_worker.wait(5000)
            app.processEvents()

            r1 = read_track_metadata(f1, root)
            r2 = read_track_metadata(f2, root)
            self.assertTrue(r1.rg_track_gain.endswith(" dB"))
            self.assertTrue(r1.rg_album_gain.endswith(" dB"))
            self.assertEqual(r1.rg_album_gain, r2.rg_album_gain)
            self.assertEqual(
                win.model.data(win.model.index(0, 18), Qt.ItemDataRole.DisplayRole),
                r1.rg_track_gain,
            )
            # ReplayGain cells get the same amber Edited This Session highlight & Was/Now tooltip
            self.assertIsNotNone(
                win.model.data(win.model.index(0, 18), Qt.ItemDataRole.BackgroundRole)
            )
            rg_tip = str(win.model.data(win.model.index(0, 18), Qt.ItemDataRole.ToolTipRole) or "")
            self.assertIn("Edited this session", rg_tip)
            self.assertIn("Was: (empty)", rg_tip)

            # Undo restores empty ReplayGain tags and clears session edit highlight
            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(read_track_metadata(f1, root).rg_track_gain, "")
            self.assertEqual(read_track_metadata(f2, root).rg_album_peak, "")
            self.assertIsNone(
                win.model.data(win.model.index(0, 18), Qt.ItemDataRole.BackgroundRole)
            )

            # Redo reapplies them
            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(read_track_metadata(f1, root).rg_track_gain, r1.rg_track_gain)
            self.assertEqual(read_track_metadata(f2, root).rg_album_peak, r2.rg_album_peak)

            # 5. Atomic Remove also clears RVA2 frames
            w_rva = WAVE(f1)
            w_rva.tags.add(RVA2(desc="track", channel=1, gain=-4.0, peak=0.8))
            w_rva.save()
            atomic_update_track_tags(
                read_track_metadata(f1, root),
                {
                    "rg_track_gain": "",
                    "rg_track_peak": "",
                    "rg_album_gain": "",
                    "rg_album_peak": "",
                },
                root,
            )
            cleared = read_track_metadata(f1, root)
            self.assertEqual(cleared.rg_track_gain, "")
            self.assertEqual(cleared.rg_track_peak, "")
            self.assertEqual(cleared.rg_album_gain, "")
            self.assertEqual(cleared.rg_album_peak, "")

            # 6. Verify ReplayGainDialog persists all options immediately & stays open on Remove
            r2_now = read_track_metadata(f2, root)
            dlg_rm = ReplayGainDialog(
                tracks=[r2_now],
                settings=settings,
                library_root=root,
                parent=win,
            )
            dlg_rm.tags_committed.connect(win._on_replaygain_tags_committed)
            dlg_rm.mode_combo.setCurrentIndex(dlg_rm.mode_combo.findData("albums_by_folders"))
            dlg_rm.lufs_spin.setValue(-16.0)
            dlg_rm.true_peak_cb.setChecked(True)
            dlg_rm.skip_existing_cb.setChecked(True)
            dlg_rm.show()
            app.processEvents()

            # Removing tags runs in-place and keeps dialog open
            dlg_rm.start_remove_tags([r2_now])
            if dlg_rm.remove_worker is not None:
                dlg_rm.remove_worker.wait(5000)
            app.processEvents()
            self.assertTrue(dlg_rm.isVisible())
            self.assertEqual(read_track_metadata(f2, root).rg_track_gain, "")
            self.assertFalse(dlg_rm.remove_btn.isEnabled())
            self.assertTrue(dlg_rm.scan_btn.isEnabled())
            self.assertEqual(dlg_rm.table.item(0, 2).text(), "Removed")
            dlg_rm.close()

            # Fresh dialog restores all saved parameters
            dlg_reopen = ReplayGainDialog(tracks=[r2_now], settings=settings, parent=win)
            self.assertEqual(dlg_reopen.mode_combo.currentData(), "albums_by_folders")
            self.assertEqual(int(round(dlg_reopen.lufs_spin.value())), -16)
            self.assertTrue(dlg_reopen.true_peak_cb.isChecked())
            self.assertTrue(dlg_reopen.skip_existing_cb.isChecked())
            dlg_reopen.close()

            # 7. PreviewPlayerBar RG toggle scales volume & guards peak clipping
            from riffle.player import PreviewPlayerBar, compute_rg_linear_scale
            bar = PreviewPlayerBar(initial_volume=100, initial_rg_enabled=True)
            bar.current_track = r1  # has negative track gain (dB)
            self.assertLess(bar.effective_volume(), 1.0)
            bar.rg_btn.setChecked(False)
            self.assertAlmostEqual(bar.effective_volume(), 1.0, places=4)
            # Peak clipping guard: +6 dB with peak 0.8 -> clamped to 1/0.8 = 1.25 (not ~2.0)
            clip_trk = Track(
                abs_path="/tmp/clip.flac",
                rel_path="clip.flac",
                title="Clip",
                artist="A",
                album_artist="",
                album="B",
                composer="",
                genre="",
                language="",
                comment="",
                year=None,
                raw_date="",
                track_num=None,
                disc_num=None,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=10,
                size=1000,
                rg_track_gain="+6.00 dB",
                rg_track_peak="0.800000",
            )
            scale, gain_db, pk = compute_rg_linear_scale(clip_trk)
            self.assertAlmostEqual(scale, 1.25, places=4)
            self.assertAlmostEqual(gain_db, 6.0, places=2)
            self.assertAlmostEqual(pk, 0.8, places=4)
            bar.close()
            win.close()

    def test_track_and_disc_num_total_edit_undo_redo(self):
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f = root / "track.wav"
            _write_silent_wav(f, seconds=1)
            trk0 = atomic_update_track_tags(
                read_track_metadata(f, root),
                {"title": "Song", "track_num": "4/10", "disc_num": "1/2"},
                root,
            )
            self.assertEqual(trk0.track_num, 4)
            self.assertEqual(trk0.track_total, 10)
            self.assertEqual(trk0.disc_num, 1)
            self.assertEqual(trk0.disc_total, 2)

            win = MainWindow()
            win.library_root = str(root)
            win.model.set_tracks([trk0])
            app.processEvents()

            # Display & Edit roles both show 4/10 and 1/2
            self.assertEqual(
                win.model.data(win.model.index(0, 0), Qt.ItemDataRole.DisplayRole), "4/10"
            )
            self.assertEqual(
                win.model.data(win.model.index(0, 0), Qt.ItemDataRole.EditRole), "4/10"
            )
            self.assertEqual(
                win.model.data(win.model.index(0, 15), Qt.ItemDataRole.DisplayRole), "1/2"
            )

            # 1. Edit Track # from "4/10" -> "5" (must remove /10, not resurrect it)
            win._start_metadata_write([trk0], "Saving #", tag_changes={"track_num": "5"})
            if win.meta_worker is not None:
                win.meta_worker.wait(5000)
            app.processEvents()
            r1 = read_track_metadata(f, root)
            self.assertEqual((r1.track_num, r1.track_total), (5, None))
            self.assertEqual(
                win.model.data(win.model.index(0, 0), Qt.ItemDataRole.DisplayRole), "5"
            )

            # 2. Undo restores "4/10"
            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            r2 = read_track_metadata(f, root)
            self.assertEqual((r2.track_num, r2.track_total), (4, 10))
            self.assertEqual(
                win.model.data(win.model.index(0, 0), Qt.ItemDataRole.DisplayRole), "4/10"
            )

            # 3. Redo reapplies "5" (without /10)
            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            r3 = read_track_metadata(f, root)
            self.assertEqual((r3.track_num, r3.track_total), (5, None))

            # 4. Edit Disc # from "1/2" -> "2" -> Undo restores "1/2" -> Redo restores "2"
            win._start_metadata_write([r3], "Saving Disc #", tag_changes={"disc_num": "2"})
            if win.meta_worker is not None:
                win.meta_worker.wait(5000)
            app.processEvents()
            d1 = read_track_metadata(f, root)
            self.assertEqual((d1.disc_num, d1.disc_total), (2, None))

            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            d2 = read_track_metadata(f, root)
            self.assertEqual((d2.disc_num, d2.disc_total), (1, 2))

            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()
            d3 = read_track_metadata(f, root)
            self.assertEqual((d3.disc_num, d3.disc_total), (2, None))
            win.close()

    def test_duplicate_finder_modes_quality_ranking_and_dialog(self):
        from riffle.app import FindDuplicatesDialog
        from riffle.duplicates import find_duplicates, track_quality_key

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Create two byte-identical WAV files and one different WAV file
            f_a = root / "copy_a.wav"
            f_b = root / "copy_b.wav"
            f_c = root / "other.wav"
            _write_silent_wav(f_a, seconds=1)
            f_b.write_bytes(f_a.read_bytes())
            _write_silent_wav(f_c, seconds=2)

            # Synthetic tracks to test all 4 modes & quality ranking cleanly
            t_hires = Track(
                abs_path=str(f_a), rel_path="copy_a.wav", title="Time", artist="Pink Floyd",
                album_artist="", album="DSOTM", composer="", genre="Rock", language="",
                comment="", year=1973, raw_date="1973", track_num=4, disc_num=1,
                fmt="FLAC", is_lossless=True, is_hires=True, bitrate=2800,
                sample_rate=96000, bit_depth=24, duration=413, size=f_a.stat().st_size,
            )
            t_mp3 = Track(
                abs_path=str(f_b), rel_path="copy_b.wav", title="Time", artist="pink  floyd!",
                album_artist="", album="DSOTM", composer="", genre="Rock", language="",
                comment="", year=1973, raw_date="1973", track_num=4, disc_num=1,
                fmt="MP3", is_lossless=False, is_hires=False, bitrate=320,
                sample_rate=44100, bit_depth=0, duration=415, size=f_b.stat().st_size,
            )
            t_live = Track(
                abs_path=str(f_c), rel_path="other.wav", title="Time", artist="Pink Floyd",
                album_artist="", album="Pulse Live", composer="", genre="Rock", language="",
                comment="", year=1995, raw_date="1995", track_num=4, disc_num=1,
                fmt="FLAC", is_lossless=True, is_hires=False, bitrate=950,
                sample_rate=44100, bit_depth=16, duration=520, size=f_c.stat().st_size,
            )

            # 1. Quality ranking: Hi-Res FLAC > 320 MP3
            self.assertGreater(track_quality_key(t_hires), track_quality_key(t_mp3))

            # 2. artist_title (±3s) matches t_hires & t_mp3 (413s vs 415s), excludes t_live (520s)
            g_at = find_duplicates([t_mp3, t_live, t_hires], mode="artist_title")
            self.assertEqual(len(g_at), 1)
            self.assertEqual(len(g_at[0].tracks), 2)
            self.assertEqual(g_at[0].best_abs_path, t_hires.abs_path)

            # 3. artist_album_title matches t_hires & t_mp3 (same album DSOTM)
            g_aat = find_duplicates([t_mp3, t_live, t_hires], mode="artist_album_title")
            self.assertEqual(len(g_aat), 1)
            self.assertEqual(len(g_aat[0].tracks), 2)

            # 4. title_duration (±3s) matches t_hires & t_mp3
            g_td = find_duplicates([t_mp3, t_live, t_hires], mode="title_duration")
            self.assertEqual(len(g_td), 1)

            # 5. exact_sha256 matches f_a & f_b (byte-identical), excludes f_c
            g_sha = find_duplicates([t_mp3, t_live, t_hires], mode="exact_sha256")
            self.assertEqual(len(g_sha), 1)
            self.assertEqual({t.abs_path for t in g_sha[0].tracks}, {str(f_a), str(f_b)})

            # 6. Headless FindDuplicatesDialog + Auto-Select Lower Quality + Remove from List + Undo
            win = MainWindow()
            win.model.set_tracks([t_hires, t_mp3, t_live])
            settings = QSettings(str(root / "dup.ini"), QSettings.Format.IniFormat)
            dlg = FindDuplicatesDialog(
                all_tracks=[t_hires, t_mp3, t_live],
                filtered_tracks=[t_hires, t_mp3, t_live],
                settings=settings,
                parent=win,
            )
            dlg.tracks_removed_from_list.connect(win._on_dups_removed_from_list)
            dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("artist_title"))
            dlg.start_scan()
            if dlg.scan_worker is not None:
                dlg.scan_worker.wait(5000)
            app.processEvents()

            self.assertEqual(dlg.tree.topLevelItemCount(), 1)
            dlg.auto_select_lower_quality()
            checked = dlg.checked_tracks()
            self.assertEqual(len(checked), 1)
            self.assertEqual(checked[0].abs_path, t_mp3.abs_path)

            # Remove Checked from List updates MainWindow & is undoable
            dlg.remove_checked_from_list()
            app.processEvents()
            self.assertEqual(len(win.model.all_tracks()), 2)
            self.assertEqual(dlg.tree.topLevelItemCount(), 0)
            win.undo_last_action()
            app.processEvents()
            self.assertEqual(len(win.model.all_tracks()), 3)
            dlg.close()

            # 7. Verify REAL Trash + Delete empty folders + Ctrl+Z Undo restores folder & file + Ctrl+Y Redo
            sub_dir = root / "EmptyAfterTrash"
            sub_dir.mkdir()
            f_sub = sub_dir / "dup_sub.wav"
            f_sub.write_bytes(f_a.read_bytes())
            t_sub = dataclasses.replace(t_mp3, abs_path=str(f_sub), rel_path="EmptyAfterTrash/dup_sub.wav")
            win.model.set_tracks([t_hires, t_sub])
            dlg2 = FindDuplicatesDialog(
                all_tracks=[t_hires, t_sub],
                filtered_tracks=[t_hires, t_sub],
                settings=settings,
                library_root=root,
                parent=win,
            )
            dlg2.tracks_trashed.connect(win._on_dups_trashed)
            dlg2.prune_empty_cb.setChecked(True)
            dlg2.start_scan()
            if dlg2.scan_worker is not None:
                dlg2.scan_worker.wait(5000)
            app.processEvents()

            # Run real TrashWorker -> triggers _on_trash_finished
            dlg2.trash_worker = TrashWorker([t_sub])
            dlg2.trash_worker.finished_trash.connect(dlg2._on_trash_finished)
            dlg2.trash_worker.start()
            dlg2.trash_worker.wait(5000)
            app.processEvents()

            self.assertFalse(f_sub.exists())
            self.assertFalse(sub_dir.exists())  # empty folder pruned
            self.assertTrue(root.exists())      # library root protected
            self.assertTrue(win.model.is_trashed(str(f_sub)))
            grp_item = dlg2.tree.topLevelItem(0)
            trashed_child = grp_item.child(1)
            self.assertTrue(trashed_child.text(0).startswith("[Moved to Trash] "))
            dlg2.close()

            # Ctrl+Z Undo recreates deleted empty folder & restores file from Trash
            win.undo_last_action()
            app.processEvents()
            self.assertTrue(sub_dir.exists())
            self.assertTrue(f_sub.exists())
            self.assertFalse(win.model.is_trashed(str(f_sub)))

            # Ctrl+Y Redo moves it back to Trash & prunes empty folder again
            win.redo_last_action()
            app.processEvents()
            self.assertFalse(f_sub.exists())
            self.assertFalse(sub_dir.exists())
            self.assertTrue(win.model.is_trashed(str(f_sub)))

            # Undo once more so TemporaryDirectory cleans up cleanly with nothing left in OS Trash
            win.undo_last_action()
            app.processEvents()
            self.assertTrue(f_sub.exists())
            win.close()

    def test_duplicate_finder_smart_normalization_and_exact_audio(self):
        """Smart duplicate finder catches parenthetical subtitles, artist variations, and identical audio with different tags."""
        import shutil
        import subprocess
        from mutagen.flac import FLAC
        from riffle.duplicates import find_duplicates

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Parenthetical subtitle & album subtitle (Breath of Fire III case)
            t_jp = _make_track(
                abs_path=str(root / "bof_jp.flac"),
                rel_path="bof_jp.flac",
                title="Falling green(降るみどり)",
                artist="Capcom Sound Team",
                album="Breath of Fire III Sound Collection(ブレス オブ ファイアIII)",
                year=2016,
                raw_date="2016-07-27",
                duration=145,
                fmt="FLAC",
                size=12_000_000,
            )
            t_en = _make_track(
                abs_path=str(root / "bof_en.flac"),
                rel_path="bof_en.flac",
                title="Falling Green",
                artist="Capcom Sound Team",
                album="Breath of Fire III Sound Collection",
                year=2006,
                raw_date="2006-01-01",
                duration=145,
                fmt="FLAC",
                size=11_500_000,
            )
            # Distinct musical versions must NOT be falsely grouped
            t_live = _make_track(
                abs_path=str(root / "bof_live.flac"),
                rel_path="bof_live.flac",
                title="Falling Green (Live)",
                artist="Capcom Sound Team",
                album="Live Concert",
                duration=145,
                fmt="FLAC",
                size=11_000_000,
            )
            t_piano = _make_track(
                abs_path=str(root / "bof_piano.flac"),
                rel_path="bof_piano.flac",
                title="Falling Green (Piano Version)",
                artist="Capcom Sound Team",
                album="Piano Arrangements",
                duration=145,
                fmt="FLAC",
                size=10_500_000,
            )
            t_act1 = _make_track(
                abs_path=str(root / "bof_act1.flac"),
                rel_path="bof_act1.flac",
                title="Falling Green (Act I)",
                artist="Capcom Sound Team",
                album="OST",
                duration=145,
                fmt="FLAC",
                size=10_000_000,
            )
            t_act2 = _make_track(
                abs_path=str(root / "bof_act2.flac"),
                rel_path="bof_act2.flac",
                title="Falling Green (Act II)",
                artist="Capcom Sound Team",
                album="OST",
                duration=145,
                fmt="FLAC",
                size=10_000_000,
            )

            for m in ("smart", "artist_title", "artist_album_title", "title_duration"):
                grps = find_duplicates([t_jp, t_en, t_live, t_piano, t_act1, t_act2], mode=m)
                self.assertEqual(len(grps), 1, f"mode={m} failed")
                self.assertEqual({t.abs_path for t in grps[0].tracks}, {t_jp.abs_path, t_en.abs_path})
                self.assertEqual(grps[0].best_reason, "Larger file size")

            # 2. Artist normalization: "The Beatles" vs "Beatles", "feat.", accents
            t_b1 = _make_track(
                abs_path=str(root / "b1.mp3"), rel_path="b1.mp3",
                title="Café (2019 Remaster)", artist="The Beyoncé feat. Guest",
                duration=210, fmt="MP3", is_lossless=False,
            )
            t_b2 = _make_track(
                abs_path=str(root / "b2.mp3"), rel_path="b2.mp3",
                title="Cafe - Remastered 2019", artist="Beyonce",
                duration=211, fmt="MP3", is_lossless=False,
            )
            g_norm = find_duplicates([t_b1, t_b2], mode="smart")
            self.assertEqual(len(g_norm), 1)
            self.assertEqual(len(g_norm[0].tracks), 2)

            # 3. Real FLAC files with completely different tags -> caught via instant FLAC STREAMINFO MD5
            ffmpeg_bin = shutil.which("ffmpeg")
            if ffmpeg_bin:
                wav_src = root / "src.wav"
                _write_silent_wav(wav_src, seconds=2)
                flac_1 = root / "audio_one.flac"
                flac_2 = root / "audio_two.flac"
                subprocess.run(
                    [ffmpeg_bin, "-nostdin", "-y", "-v", "error", "-i", str(wav_src), str(flac_1)],
                    stdin=subprocess.DEVNULL, check=True,
                )
                flac_2.write_bytes(flac_1.read_bytes())

                # Give flac_1 and flac_2 totally different metadata so byte SHA-256 & tag modes cannot match
                f1_tag = FLAC(flac_1)
                f1_tag["title"] = ["Track 01"]
                f1_tag["artist"] = ["Unknown Rip"]
                f1_tag.save()
                f2_tag = FLAC(flac_2)
                f2_tag["title"] = ["Falling Green (Remastered Deluxe)"]
                f2_tag["artist"] = ["Capcom Sound Team"]
                f2_tag["comment"] = ["A much longer comment to guarantee different file size and SHA-256"]
                f2_tag.save()

                self.assertNotEqual(flac_1.read_bytes(), flac_2.read_bytes())

                trk_f1 = _make_track(
                    abs_path=str(flac_1), rel_path="audio_one.flac",
                    title="Track 01", artist="Unknown Rip", duration=2, fmt="FLAC",
                    size=flac_1.stat().st_size,
                )
                trk_f2 = _make_track(
                    abs_path=str(flac_2), rel_path="audio_two.flac",
                    title="Falling Green", artist="Capcom Sound Team", duration=2, fmt="FLAC",
                    size=flac_2.stat().st_size,
                )
                trk_wav = _make_track(
                    abs_path=str(wav_src), rel_path="src.wav",
                    title="Unrelated WAV", artist="Nobody", duration=2, fmt="WAV",
                    size=wav_src.stat().st_size,
                )

                # SHA-256 cannot match because tags differ
                self.assertEqual(find_duplicates([trk_f1, trk_f2], mode="exact_sha256"), [])

                # Default "smart" mode catches the two FLACs instantaneously via STREAMINFO MD5
                g_smart_flac = find_duplicates([trk_f1, trk_f2], mode="smart")
                self.assertEqual(len(g_smart_flac), 1)
                self.assertIn("[Exact Audio]", g_smart_flac[0].label)
                self.assertEqual({t.abs_path for t in g_smart_flac[0].tracks}, {str(flac_1), str(flac_2)})

                # Deep "exact_audio" mode catches FLAC + FLAC + WAV trio with identical PCM audio!
                g_exact_all = find_duplicates([trk_f1, trk_f2, trk_wav], mode="exact_audio")
                self.assertEqual(len(g_exact_all), 1)
                self.assertEqual(
                    {t.abs_path for t in g_exact_all[0].tracks},
                    {str(flac_1), str(flac_2), str(wav_src)},
                )

    def test_folder_cleaner_categories_safety_and_undo_redo(self):
        from riffle.app import FolderCleanerDialog
        from riffle.cleaner import CleanExecuteWorker, is_os_junk_file, scan_for_junk_and_empty

        # OS folder-customization/localization & launcher files must NEVER be treated as junk
        for keep_name in (".directory", "desktop.ini", "Desktop.ini", ".localized", "Riffle.desktop", "cover.jpg"):
            self.assertFalse(is_os_junk_file(keep_name), f"{keep_name} must not be flagged as OS junk")
        for junk_name in (".DS_Store", "Thumbs.db", "ehthumbs.db", "._01 Track.flac", "dl.tmp", "dl.part", "dl.crdownload"):
            self.assertTrue(is_os_junk_file(junk_name), f"{junk_name} should be flagged as OS junk")

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()

            # 1. Valid album folder: audio + cover.jpg + .DS_Store + folder-customization files
            valid_album = root / "Pink Floyd" / "DSOTM"
            valid_album.mkdir(parents=True)
            audio_f = valid_album / "01 Time.wav"
            _write_silent_wav(audio_f, seconds=1)
            cover_f = valid_album / "cover.jpg"
            cover_f.write_bytes(b"fakejpg")
            ds_f = valid_album / ".DS_Store"
            ds_f.write_bytes(b"junk")
            kde_dir_f = valid_album / ".directory"
            kde_dir_f.write_text("[Desktop Entry]\nIcon=folder-music\n")
            win_ini_f = valid_album / "desktop.ini"
            win_ini_f.write_text("[.ShellClassInfo]\nIconResource=icon.ico,0\n")
            mac_loc_f = valid_album / ".localized"
            mac_loc_f.write_bytes(b"")
            launcher_f = valid_album / "Shortcut.desktop"
            launcher_f.write_text("[Desktop Entry]\nType=Application\n")

            # 2. Strictly empty nested folder
            empty_nested = root / "EmptyArtist" / "EmptyAlbum"
            empty_nested.mkdir(parents=True)

            # 3. Orphan (audio-less) folder with leftover non-audio files
            orphan_dir = root / "OldMovedAlbum"
            orphan_dir.mkdir()
            (orphan_dir / "cover.jpg").write_bytes(b"oldart")
            (orphan_dir / "album.nfo").write_text("info")

            # Scan and verify strict safety rules
            cands = scan_for_junk_and_empty(root)
            by_cat = {}
            for c in cands:
                by_cat.setdefault(c.category, []).append(c)

            self.assertEqual(len(by_cat.get("empty_dir", [])), 1)
            self.assertEqual(by_cat["empty_dir"][0].path, root / "EmptyArtist")
            self.assertTrue(by_cat["empty_dir"][0].default_checked)

            self.assertEqual(len(by_cat.get("os_junk", [])), 1)
            self.assertEqual(by_cat["os_junk"][0].path, ds_f)
            self.assertTrue(by_cat["os_junk"][0].default_checked)

            self.assertEqual(len(by_cat.get("orphan_dir", [])), 1)
            self.assertEqual(by_cat["orphan_dir"][0].path, orphan_dir)
            # Orphan folders MUST be unchecked by default for safety
            self.assertFalse(by_cat["orphan_dir"][0].default_checked)

            # Audio, valid album folder & OS folder-customization files are NEVER flagged
            flagged_paths = {c.path for c in cands}
            self.assertNotIn(audio_f, flagged_paths)
            self.assertNotIn(cover_f, flagged_paths)
            self.assertNotIn(valid_album, flagged_paths)
            self.assertNotIn(kde_dir_f, flagged_paths)
            self.assertNotIn(win_ini_f, flagged_paths)
            self.assertNotIn(mac_loc_f, flagged_paths)
            self.assertNotIn(launcher_f, flagged_paths)

            # 4. Headless FolderCleanerDialog + clean safe items + Ctrl+Z Undo & Ctrl+Y Redo
            win = MainWindow()
            win.library_root = str(root)
            settings = QSettings(str(root / "clean.ini"), QSettings.Format.IniFormat)
            dlg = FolderCleanerDialog(
                initial_root=str(root),
                settings=settings,
                undo_cb=win.undo_last_action,
                redo_cb=win.redo_last_action,
                parent=win,
            )
            dlg.clean_committed.connect(win._on_folder_clean_committed)
            dlg.start_scan()
            if dlg.scan_worker is not None:
                dlg.scan_worker.wait(5000)
            app.processEvents()

            # Default checked = EmptyArtist + .DS_Store (NOT orphan_dir)
            checked = dlg.checked_candidates()
            self.assertEqual({c.category for c in checked}, {"empty_dir", "os_junk"})

            # Execute clean
            dlg._last_protected = [root]
            dlg.exec_worker = CleanExecuteWorker(checked, protected_roots=[root])
            dlg.exec_worker.finished_clean.connect(dlg._on_clean_finished)
            dlg.exec_worker.start()
            dlg.exec_worker.wait(5000)
            app.processEvents()

            self.assertFalse((root / "EmptyArtist").exists())
            self.assertFalse(ds_f.exists())
            # Valid album, audio, cover.jpg, and unchecked orphan_dir stay 100% intact
            self.assertTrue(audio_f.exists())
            self.assertTrue(cover_f.exists())
            self.assertTrue(orphan_dir.exists())

            # Ctrl+Z Undo restores both EmptyArtist/EmptyAlbum and .DS_Store (FreeDesktop Trash on POSIX)
            if sys.platform != "win32":
                win.undo_last_action()
                app.processEvents()
                self.assertTrue(empty_nested.exists())
                self.assertTrue(ds_f.exists())

                # Ctrl+Y Redo cleans them again
                win.redo_last_action()
                app.processEvents()
                self.assertFalse((root / "EmptyArtist").exists())
                self.assertFalse(ds_f.exists())

                # Final undo so nothing remains in system Trash
                win.undo_last_action()
                app.processEvents()
                self.assertTrue(ds_f.exists())
            dlg.close()
            win.close()

    def test_media_transport_and_duplicates_shortcuts(self):
        from PyQt6.QtGui import QKeySequence, QShortcut
        from PyQt6.QtWidgets import QApplication
        from riffle.app import MainWindow, ShortcutCheatsheetDialog

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        try:
            # 1. Verify QShortcut bindings on MainWindow
            keys = {s.key().toString() for s in win.findChildren(QShortcut)}
            self.assertIn(QKeySequence("Ctrl+Shift+F").toString(), keys)
            self.assertNotIn(QKeySequence("Ctrl+Shift+D").toString(), keys)
            for seq in (
                "Alt+Left",
                "Alt+Right",
                "Ctrl+Left",
                "Ctrl+Right",
                "Ctrl+Shift+Left",
                "Ctrl+Shift+Right",
            ):
                self.assertIn(QKeySequence(seq).toString(), keys)

            # 2. Verify Find Duplicates button tooltip & Actions menu label
            self.assertIn("Ctrl+Shift+F", win.find_dups_btn.toolTip())
            self.assertIn("Ctrl+Shift+F", win.find_dups_act.text())

            # 3. Verify F1 cheatsheet entries
            shortcut_keys = {entry[1] for entry in ShortcutCheatsheetDialog.SHORTCUTS}
            self.assertIn("Ctrl+Shift+F", shortcut_keys)
            self.assertNotIn("Ctrl+Shift+D", shortcut_keys)
            self.assertIn("Ctrl+Left / Ctrl+Right", shortcut_keys)
            self.assertIn("Ctrl+Shift+Left / Ctrl+Shift+Right", shortcut_keys)

            # 4. Verify PreviewPlayerBar.seek_relative (clamping + no-op when unloaded)
            self.assertFalse(win.player_bar.seek_relative(2000))

            class _FakePlayer:
                def __init__(self, pos_ms: int = 3000):
                    self._pos = pos_ms

                def position(self) -> int:
                    return self._pos

                def setPosition(self, pos_ms: int):
                    self._pos = pos_ms

                def playbackState(self):
                    from PyQt6.QtMultimedia import QMediaPlayer
                    return getattr(self, "_state", QMediaPlayer.PlaybackState.PausedState)

                def pause(self):
                    from PyQt6.QtMultimedia import QMediaPlayer
                    self._state = QMediaPlayer.PlaybackState.PausedState

            fake = _FakePlayer(3000)
            win.player_bar.player = fake
            win.player_bar.current_track = _make_track(duration=10)
            win.player_bar._duration_ms = 10000
            win.player_bar.seek_slider.setRange(0, 10000)

            self.assertTrue(win.player_bar.seek_relative(2000))
            self.assertEqual(fake.position(), 5000)
            self.assertTrue(win.player_bar.seek_relative(5000))
            self.assertEqual(fake.position(), 10000)
            # Clamps at duration
            self.assertTrue(win.player_bar.seek_relative(5000))
            self.assertEqual(fake.position(), 10000)
            # Back 5s -> 5000, back 2s -> 3000, back 5s -> clamps at 0
            self.assertTrue(win.player_bar.seek_relative(-5000))
            self.assertEqual(fake.position(), 5000)
            self.assertTrue(win.player_bar.seek_relative(-2000))
            self.assertEqual(fake.position(), 3000)
            self.assertTrue(win.player_bar.seek_relative(-5000))
            self.assertEqual(fake.position(), 0)

            # 5. Verify _on_seek_shortcut yields to focused QLineEdit instead of seeking
            win.show()
            app.processEvents()
            win.search_edit.setText("hello world")
            win.search_edit.setCursorPosition(0)
            win.search_edit.setFocus()
            app.processEvents()
            fake.setPosition(4000)
            win._on_seek_shortcut(2000, False)
            if QApplication.focusWidget() is win.search_edit:
                self.assertEqual(fake.position(), 4000)
                self.assertGreater(win.search_edit.cursorPosition(), 0)

            # 6. Verify FindDuplicatesDialog slim seekbar & matching transport shortcuts
            from PyQt6.QtWidgets import QToolButton
            from riffle.app import FindDuplicatesDialog

            with tempfile.TemporaryDirectory() as tmp:
                dup_dlg = FindDuplicatesDialog(
                    all_tracks=[win.player_bar.current_track],
                    filtered_tracks=[win.player_bar.current_track],
                    settings=QSettings(str(Path(tmp) / "dup_seek.ini"), QSettings.Format.IniFormat),
                    player_bar=win.player_bar,
                    parent=win,
                )
                try:
                    self.assertIsInstance(dup_dlg.preview_btn, QToolButton)
                    self.assertIsInstance(dup_dlg.stop_preview_btn, QToolButton)
                    dup_keys = {s.key().toString() for s in dup_dlg.findChildren(QShortcut)}
                    for seq in ("Space", "Ctrl+Left", "Ctrl+Right", "Ctrl+Shift+Left", "Ctrl+Shift+Right"):
                        self.assertIn(QKeySequence(seq).toString(), dup_keys)
                    dup_dlg._seek_preview(2000)
                    self.assertEqual(fake.position(), 6000)
                    self.assertEqual(dup_dlg.dup_seek_slider.value(), 6000)
                    dup_dlg._seek_preview(-5000)
                    self.assertEqual(fake.position(), 1000)
                    self.assertEqual(dup_dlg.dup_seek_slider.value(), 1000)
                    # Playing inside Duplicate Finder auto-pauses when the dialog closes
                    from PyQt6.QtMultimedia import QMediaPlayer
                    fake._state = QMediaPlayer.PlaybackState.PlayingState
                    dup_dlg._played_in_dialog = True
                    dup_dlg._on_dialog_finished()
                    self.assertEqual(fake.playbackState(), QMediaPlayer.PlaybackState.PausedState)
                finally:
                    dup_dlg.close()
        finally:
            win.player_bar.player = None
            win.player_bar.current_track = None
            win.close()

    def test_intuitive_smart_search_accents_or_fields_specs_and_ctrl_f(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeyEvent, QKeySequence, QShortcut
        from PyQt6.QtWidgets import QApplication
        from riffle.app import FilterCriteria, MainWindow, TrackFilterProxyModel, TrackTableModel

        app = QApplication.instance() or QApplication([])
        tracks = [
            _make_track(
                abs_path="/tmp/lib/Beyonce/Lemonade/01 Don't Hurt Yourself.flac",
                rel_path="Beyonce/Lemonade/01 Don't Hurt Yourself.flac",
                title="Don’t Hurt Yourself",
                artist="Beyoncé",
                album="Lemonade",
                genre="Pop",
                language="English",
                year=2016,
                raw_date="2016-04-23",
                fmt="FLAC",
                is_lossless=True,
                is_hires=True,
                bit_depth=24,
                sample_rate=96000,
            ),
            _make_track(
                abs_path="/tmp/lib/ACDC/Highway/01 Highway.mp3",
                rel_path="ACDC/Highway/01 Highway.mp3",
                title="Dead or Alive",
                artist="AC/DC",
                album="Back in Black",
                genre="Rock",
                language="English",
                year=1979,
                raw_date="1979",
                fmt="MP3",
                is_lossless=False,
                is_hires=False,
                bit_depth=0,
                sample_rate=44100,
                bitrate=320,
            ),
            _make_track(
                abs_path="/tmp/lib/Miles/KindOfBlue/01 So What.dsf",
                rel_path="Miles/KindOfBlue/01 So What.dsf",
                title="So What",
                artist="Miles Davis",
                album="Kind of Blue",
                genre="Jazz",
                language="Instrumental",
                year=1959,
                raw_date="1959",
                fmt="DSF",
                is_lossless=True,
                is_hires=True,
                bit_depth=1,
                sample_rate=2822400,
            ),
            _make_track(
                abs_path="/tmp/lib/LiveJazz/01 Blue Live.flac",
                rel_path="LiveJazz/01 Blue Live.flac",
                title="Blue in Green (Live)",
                artist="Miles Davis",
                album="Live at Plugged Nickel",
                genre="Blues",
                language="Japanese",
                comment="Re:Zero OST tribute",
                year=2022,
                raw_date="2022",
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bit_depth=16,
                sample_rate=44100,
            ),
            _make_track(
                abs_path="/tmp/lib/HiRes192/01 Ultra.flac",
                rel_path="HiRes192/01 Ultra.flac",
                title="Ultra Master",
                artist="Foreigner",
                album="Agent Provocateur",
                genre="Rock",
                language="English",
                year=1984,
                raw_date="1984-12-14",
                fmt="FLAC",
                is_lossless=True,
                is_hires=True,
                bit_depth=24,
                sample_rate=192000,
                bitrate=5400,
            ),
            _make_track(
                abs_path="/tmp/lib/Shemonti/192_folder/01 Song.mp3",
                rel_path="Shemonti/192_folder/01 Song.mp3",
                title="False Positive MP3",
                artist="Shemonti",
                album="Album 1996",
                genre="Pop",
                language="Bengali",
                year=1996,
                raw_date="1996-01-01",
                fmt="MP3",
                is_lossless=False,
                is_hires=False,
                bit_depth=0,
                sample_rate=44100,
                bitrate=192,
            ),
            _make_track(
                abs_path="/tmp/lib/Aaron/01 Track 2024.flac",
                rel_path="Aaron/01 Track 2024.flac",
                title="False Positive 2024",
                artist="Aaron",
                album="Single 2024",
                genre="Pop",
                language="English",
                comment="track 192",
                year=2024,
                raw_date="2024-05-01",
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bit_depth=16,
                sample_rate=44100,
                bitrate=720,
            ),
        ]

        model = TrackTableModel()
        model.set_tracks(tracks)
        proxy = TrackFilterProxyModel()
        proxy.setSourceModel(model)

        def _titles(q: str) -> list[str]:
            proxy.set_criteria(FilterCriteria(general=q))
            out = []
            for r in range(proxy.rowCount()):
                src = proxy.mapToSource(proxy.index(r, 0))
                out.append(model.track_at(src.row()).title)
            return out

        # 1. Accent & punctuation tolerance
        self.assertEqual(_titles("beyonce"), ["Don’t Hurt Yourself"])
        self.assertEqual(_titles("dont hurt"), ["Don’t Hurt Yourself"])
        self.assertEqual(_titles("ac dc"), ["Dead or Alive"])

        # 2. OR / | matching + negation + lowercase 'or' stays literal
        self.assertEqual(_titles("jazz | blues -live"), ["So What"])
        self.assertEqual(_titles("MP3 OR DSF"), ["Dead or Alive", "So What", "False Positive MP3"])
        self.assertEqual(_titles("dead or alive"), ["Dead or Alive"])

        # 3. Field prefixes, year ranges, and unknown prefix fallback
        self.assertEqual(_titles('artist:"miles davis" -album:live'), ["So What"])
        self.assertEqual(_titles("year:1970-1985"), ["Dead or Alive", "Ultra Master"])
        self.assertEqual(_titles("year:>=2020"), ["Blue in Green (Live)", "False Positive 2024"])
        self.assertEqual(_titles("year:<1965"), ["So What"])
        self.assertEqual(_titles("lang:japanese"), ["Blue in Green (Live)"])
        self.assertEqual(_titles("re:zero"), ["Blue in Green (Live)"])

        # 4. Audio quality specs in main search box (bound <number> <unit>, zero false positives!)
        self.assertEqual(_titles("192 khz"), ["Ultra Master"])
        self.assertEqual(_titles("192khz"), ["Ultra Master"])
        self.assertEqual(_titles("96 khz"), ["Don’t Hurt Yourself"])
        self.assertEqual(_titles("96 khz | 192 khz"), ["Don’t Hurt Yourself", "Ultra Master"])
        self.assertEqual(_titles("24 bit"), ["Don’t Hurt Yourself", "Ultra Master"])
        self.assertEqual(_titles("24-bit"), ["Don’t Hurt Yourself", "Ultra Master"])
        self.assertEqual(_titles("24bit 96khz"), ["Don’t Hurt Yourself"])
        self.assertEqual(_titles("192 kbps"), ["False Positive MP3"])
        self.assertEqual(_titles("320 kbps"), ["Dead or Alive"])
        self.assertEqual(_titles("1 bit"), ["So What"])
        self.assertEqual(_titles("dsd"), ["So What"])
        self.assertEqual(_titles("fmt:dsd"), ["So What"])
        self.assertEqual(_titles("lossy"), ["Dead or Alive", "False Positive MP3"])
        self.assertEqual(_titles("hi-res"), ["Don’t Hurt Yourself", "So What", "Ultra Master"])
        self.assertEqual(_titles("flac -16 bit"), ["Don’t Hurt Yourself", "Ultra Master"])

        # 5. Zero haystack pollution from synthetic spec words
        self.assertEqual(_titles("loss"), [])
        self.assertEqual(_titles("bit"), [])
        self.assertEqual(_titles("khz"), [])
        self.assertEqual(_titles("kbps"), [])

        # 6. Smooth live typing: unclosed quote & dangling field prefix
        self.assertEqual(_titles('"so what'), ["So What"])
        self.assertEqual(_titles('artist:"miles davis'), ["So What", "Blue in Green (Live)"])
        self.assertEqual(len(_titles("artist:")), len(tracks))

        # 7. Accent-tolerant dedicated Artist/Album/Title filter boxes
        proxy.set_criteria(FilterCriteria(artist="beyonce"))
        self.assertEqual(proxy.rowCount(), 1)
        self.assertEqual(
            model.track_at(proxy.mapToSource(proxy.index(0, 0)).row()).title,
            "Don’t Hurt Yourself",
        )
        proxy.set_criteria(FilterCriteria())

        # 5. Ctrl+F shortcut & Esc clears search_edit
        win = MainWindow()
        try:
            keys = {s.key().toString() for s in win.findChildren(QShortcut)}
            self.assertIn(QKeySequence("Ctrl+F").toString(), keys)
            win.search_edit.setText("jazz")
            esc_ev = QKeyEvent(
                QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier
            )
            win.eventFilter(win.search_edit, esc_ev)
            self.assertEqual(win.search_edit.text(), "")
        finally:
            win.close()

    def test_bit_depth_column_display_sorting_and_default_visibility(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        from riffle.app import MainWindow, TrackFilterProxyModel, TrackTableModel

        app = QApplication.instance() or QApplication([])
        bd_col = TrackTableModel.COLUMNS.index("Bit Depth")
        self.assertEqual(bd_col, 22)
        self.assertNotIn(bd_col, TrackTableModel.DEFAULT_HIDDEN_COLS)
        self.assertIn(bd_col, TrackTableModel.RIGHT_ALIGNED_COLS)

        tracks = [
            _make_track(abs_path="/tmp/a.mp3", title="Lossy", fmt="MP3", is_lossless=False, bit_depth=0),
            _make_track(abs_path="/tmp/b.flac", title="CD", fmt="FLAC", bit_depth=16),
            _make_track(abs_path="/tmp/c.flac", title="HiRes", fmt="FLAC", is_hires=True, bit_depth=24),
            _make_track(abs_path="/tmp/d.dsf", title="DSD", fmt="DSF", is_hires=True, bit_depth=1),
        ]
        model = TrackTableModel()
        model.set_tracks(tracks)
        self.assertEqual(model.data(model.index(0, bd_col), Qt.ItemDataRole.DisplayRole), "")
        self.assertEqual(model.data(model.index(1, bd_col), Qt.ItemDataRole.DisplayRole), "16-bit")
        self.assertEqual(model.data(model.index(2, bd_col), Qt.ItemDataRole.DisplayRole), "24-bit")
        self.assertEqual(model.data(model.index(3, bd_col), Qt.ItemDataRole.DisplayRole), "1-bit (DSD)")

        proxy = TrackFilterProxyModel()
        proxy.setSourceModel(model)
        proxy.sort(bd_col, Qt.SortOrder.DescendingOrder)
        sorted_titles = [
            model.track_at(proxy.mapToSource(proxy.index(r, 0)).row()).title
            for r in range(proxy.rowCount())
        ]
        self.assertEqual(sorted_titles, ["HiRes", "CD", "DSD", "Lossy"])

        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow(settings=QSettings(str(Path(tmp) / "bd.ini"), QSettings.Format.IniFormat))
            try:
                self.assertFalse(win.table.isColumnHidden(bd_col))
            finally:
                win.close()

    def test_song_info_dialog_alt_enter_properties_tags_and_nav(self):
        from PyQt6.QtGui import QKeySequence, QShortcut
        from PyQt6.QtWidgets import QApplication
        from riffle.app import AllTagsDialog, MainWindow, ShortcutCheatsheetDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "01 First.wav"
            f2 = root / "02 Second.wav"
            _write_silent_wav(f1, seconds=2, sample_rate=48000, sampwidth=3)
            _write_silent_wav(f2, seconds=3, sample_rate=44100, sampwidth=2)

            t1 = atomic_update_track_tags(
                read_track_metadata(f1, root),
                {
                    "title": "First Song",
                    "artist": "The Band",
                    "album": "Debut LP",
                    "date": "2024-06-15",
                    "rg_track_gain": "-5.25 dB",
                    "rg_track_peak": "0.910000",
                },
                root,
            )
            t2 = atomic_update_track_tags(
                read_track_metadata(f2, root),
                {"title": "Second Song", "artist": "The Band", "album": "Debut LP"},
                root,
            )

            win = MainWindow()
            try:
                keys = {s.key().toString() for s in win.findChildren(QShortcut)}
                self.assertIn(QKeySequence("Alt+Return").toString(), keys)
                self.assertIn(QKeySequence("Alt+Enter").toString(), keys)
                self.assertIn(QKeySequence("Ctrl+E").toString(), keys)
                cs_keys = {entry[1] for entry in ShortcutCheatsheetDialog.SHORTCUTS}
                self.assertIn("Alt+Enter", cs_keys)

                # Alt+Enter opens unified AllTagsDialog on Properties tab (index 0)
                dlg = AllTagsDialog(
                    track=t1,
                    track_list=[t1, t2],
                    current_index=0,
                    initial_tab="properties",
                    parent=win,
                )
                try:
                    self.assertEqual(dlg.tabs.currentIndex(), 0)
                    self.assertEqual(dlg.pos_lbl.text(), "1 / 2")
                    self.assertEqual(dlg.props_tree.topLevelItemCount(), 4)
                    self.assertGreater(dlg.tags_table.rowCount(), 0)
                    self.assertIn("24-bit", dlg._plain_report)
                    self.assertIn("48,000 Hz (48 kHz)", dlg._plain_report)
                    self.assertIn("2 (Stereo)", dlg._plain_report)
                    self.assertIn("-5.25 dB", dlg._plain_report)

                    # Tag filter in All Tags editor tab works live
                    dlg.filter_edit.setText("First Song")
                    vis_tags = [
                        r for r in range(dlg.tags_table.rowCount())
                        if not dlg.tags_table.isRowHidden(r)
                    ]
                    self.assertEqual(len(vis_tags), 1)
                    dlg.filter_edit.clear()

                    dlg._copy_all_info()
                    self.assertIn("First Song", QApplication.clipboard().text())

                    # Step to next song across both tabs
                    dlg.step_track(1)
                    self.assertEqual(dlg.pos_lbl.text(), "2 / 2")
                    self.assertIn("Second Song", dlg._plain_report)
                    self.assertIn("16-bit", dlg._plain_report)
                finally:
                    dlg.close()

                # Ctrl+E opens unified AllTagsDialog on All Tags editor tab (index 1)
                dlg_tags = AllTagsDialog(
                    track=t1,
                    initial_tab="tags",
                    parent=win,
                )
                try:
                    self.assertEqual(dlg_tags.tabs.currentIndex(), 1)
                finally:
                    dlg_tags.close()
            finally:
                win.close()

    def test_undo_redo_history_dropdown_and_queued_multistep(self):
        from PyQt6.QtWidgets import QApplication
        from riffle.app import MainWindow
        from riffle.undo import CrateSnapshotAction, TagEditAction

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "01 Track.wav"
            _write_silent_wav(f1, seconds=1)
            t0 = atomic_update_track_tags(
                read_track_metadata(f1, root), {"title": "Original", "artist": "Band"}, root
            )
            t1 = atomic_update_track_tags(t0, {"title": "Edited 1"}, root)

            win = MainWindow(settings=QSettings(str(root / "uh.ini"), QSettings.Format.IniFormat))
            try:
                win.library_root = str(root)
                win.model.set_tracks([t1])
                win.crate_panel.set_tracks_snapshot([t1])

                # Push 3 mixed actions: sync Crate -> async TagEdit -> sync Crate
                win.undo_manager.push(CrateSnapshotAction("Add to Crate", [], [t0]))
                win.undo_manager.push(
                    TagEditAction(
                        "Edit Title (1 song)",
                        {t1.abs_path: {"title": "Original"}},
                        {t1.abs_path: {"title": "Edited 1"}},
                    )
                )
                win.undo_manager.push(CrateSnapshotAction("Update Crate", [t0], [t1]))
                win._refresh_undo_buttons()

                # Verify newest-first history & dropdown menu population
                hist = win.undo_manager.undo_history()
                self.assertEqual(
                    [a.label for a in hist],
                    ["Update Crate", "Edit Title (1 song)", "Add to Crate"],
                )
                win._populate_undo_history_menu(True)
                menu_texts = [a.text() for a in win.undo_menu.actions() if not a.isSeparator()]
                self.assertTrue(menu_texts[0].startswith("1. Update Crate"))
                self.assertTrue(menu_texts[1].startswith("2. Edit Title (1 song)"))
                self.assertTrue(menu_texts[2].startswith("3. Add to Crate"))
                self.assertIn("3 step(s)", menu_texts[-1])

                # Multi-step Undo (3 steps across sync + async + sync)
                win.undo_steps(3, confirm=False)
                for _ in range(50):
                    if win._undo_meta_worker is not None:
                        win._undo_meta_worker.wait(5000)
                    app.processEvents()
                    if not win._is_undo_worker_busy() and not win._pending_undo_ops:
                        break

                self.assertEqual(win.undo_manager.undo_count(), 0)
                self.assertEqual(win.undo_manager.redo_count(), 3)
                self.assertEqual(win.crate_panel.count(), 0)
                self.assertEqual(read_track_metadata(f1, root).title, "Original")

                # Verify Redo dropdown menu & multi-step Redo (2 steps)
                win._populate_undo_history_menu(False)
                redo_texts = [a.text() for a in win.redo_menu.actions() if not a.isSeparator()]
                self.assertTrue(redo_texts[0].startswith("1. Add to Crate"))
                self.assertTrue(redo_texts[1].startswith("2. Edit Title (1 song)"))

                win.redo_steps(2, confirm=False)
                for _ in range(50):
                    if win._undo_meta_worker is not None:
                        win._undo_meta_worker.wait(5000)
                    app.processEvents()
                    if not win._is_undo_worker_busy() and not win._pending_undo_ops:
                        break

                self.assertEqual(win.undo_manager.undo_count(), 2)
                self.assertEqual(win.undo_manager.redo_count(), 1)
                self.assertEqual(read_track_metadata(f1, root).title, "Edited 1")
            finally:
                win.close()

    def test_project_audit_edge_case_fixes(self):
        from riffle.cleaner import scan_for_junk_and_empty
        from riffle.player import compute_rg_linear_scale
        from riffle.replaygain import parse_rsgain_tsv
        from riffle.scanner import collect_audio_files_from_paths, read_track_metadata
        from riffle.spotify import (
            SpotifyTrack,
            match_spotify_tracks_to_library,
            parse_spotify_csv,
        )
        from riffle.tag_editor import validate_new_tag_key

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()

            # 1. cleaner.py: symlinked music folder must NOT cause parent to be flagged as orphan_dir
            real_music = root / "RealMusic"
            real_music.mkdir()
            _write_silent_wav(real_music / "song.wav", seconds=1)
            lib = root / "Lib"
            lib.mkdir()
            parent_with_link = lib / "LinkedGroup"
            parent_with_link.mkdir()
            symlink_created = False
            try:
                os.symlink(real_music, parent_with_link / "MusicLink")
                symlink_created = True
            except OSError as exc:
                if getattr(exc, "winerror", None) != 1314:
                    raise
            # Also: unchecked orphan folder must NOT hide strictly empty subfolder
            orphan_parent = lib / "OrphanParent"
            orphan_parent.mkdir()
            (orphan_parent / "notes.txt").write_text("hi")
            empty_sub = orphan_parent / "EmptySub"
            empty_sub.mkdir()

            cands = scan_for_junk_and_empty(
                lib, include_empty=True, include_os_junk=True, include_orphan=True
            )
            cand_paths = {c.path for c in cands}
            if symlink_created:
                self.assertNotIn(parent_with_link, cand_paths)

            cands_no_orphan = scan_for_junk_and_empty(
                lib, include_empty=True, include_os_junk=False, include_orphan=False
            )
            self.assertIn(empty_sub, {c.path for c in cands_no_orphan})

            # 2. scanner.py: dropped folder containing outside symlink must not crash read_track_metadata
            drop_dir = root / "DropFolder"
            drop_dir.mkdir()
            drop_symlink_ok = False
            try:
                os.symlink(real_music / "song.wav", drop_dir / "ext_link.wav")
                drop_symlink_ok = True
            except OSError as exc:
                if getattr(exc, "winerror", None) != 1314:
                    raise
            if drop_symlink_ok:
                pairs = collect_audio_files_from_paths([drop_dir])
                self.assertEqual(len(pairs), 1)
                trk = read_track_metadata(pairs[0][0], pairs[0][1])
                self.assertEqual(trk.fmt, "WAV")

            # 3. replaygain.py: partial album failure matches surviving track by full path / basename
            t_ok = _make_track(abs_path=str(real_music / "song.wav"), title="Song OK")
            t_bad = _make_track(abs_path=str(real_music / "broken.wav"), title="Song Bad")
            tsv = (
                "Filename\tLoudness (LUFS)\tGain (dB)\tPeak\tPeak (dB)\tPeak Type\tClipping\n"
                f"{str((real_music / 'song.wav').resolve())}\t-14.0\t-4.00\t0.800000\t-1.94\tSample\tN\n"
                "Album\t-14.0\t-4.00\t0.800000\t-1.94\tSample\tN\n"
            )
            rg_res = parse_rsgain_tsv(tsv, [t_ok, t_bad], "Album", album_mode=True)
            self.assertEqual(rg_res[0].status, "OK")
            self.assertEqual(rg_res[0].track_gain, "-4.00 dB")
            self.assertTrue(rg_res[1].status.startswith("Error"))

            # 4. spotify.py: multiline CSV field + HH:MM:SS duration + fuzzy fallback when other artist shares title
            csv_p = root / "export.csv"
            csv_p.write_text(
                'Track Name,Artist Name(s),Album Name,Duration\n'
                '"Hello\nWorld",Artist A,Album A,0:03:45\n',
                encoding="utf-8",
            )
            sp_res = parse_spotify_csv(csv_p)
            self.assertEqual(len(sp_res.tracks), 1)
            self.assertEqual(sp_res.tracks[0].duration_sec, 225)

            lib_tracks = [
                _make_track(abs_path="/tmp/other.flac", title="Time", artist="Other Band"),
                _make_track(abs_path="/tmp/pf.flac", title="Time (2011 Remastered)", artist="Pink Floyd"),
            ]
            sp_q = [SpotifyTrack(index=1, title="Time", artist="Pink Floyd", album="DSOTM")]
            matches = match_spotify_tracks_to_library(sp_q, lib_tracks)
            self.assertEqual(matches[0].best_track.artist, "Pink Floyd")

            # 5. tag_editor.py: lowercase comm:/uslt: normalized to uppercase
            ok_c, key_c, _ = validate_new_tag_key("comm:MyDesc:eng", "id3")
            self.assertTrue(ok_c)
            self.assertEqual(key_c, "COMM:MyDesc:eng")

            # 6. player.py: corrupt +99999 dB ReplayGain clamped without OverflowError
            t_crazy = _make_track(rg_track_gain="+99999 dB", rg_track_peak="")
            scale, _, _ = compute_rg_linear_scale(t_crazy)
            self.assertGreater(scale, 0.0)

    def test_header_menu_adds_column_immediately_right_of_clicked_column(self):
        from PyQt6.QtCore import QSettings
        from riffle.app import MainWindow

        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "col_insert.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            header = win.table.horizontalHeader()

            # Default: Artist is col 2 (visible); hide Bit Depth (col 22, at far right)
            self.assertFalse(win.table.isColumnHidden(2))
            win._toggle_table_column(22, False)
            self.assertTrue(win.table.isColumnHidden(22))

            # 1. Right-click Artist (col 2), enable Bit Depth (col 22, to the right)
            win._toggle_table_column(22, True, insert_after_col=2)
            self.assertFalse(win.table.isColumnHidden(22))
            self.assertEqual(header.visualIndex(22), header.visualIndex(2) + 1)

            # 2. Hide Track # (col 0, to the left of Album col 4), then right-click Album and re-enable Track #
            win._toggle_table_column(0, False)
            self.assertTrue(win.table.isColumnHidden(0))
            win._toggle_table_column(0, True, insert_after_col=4)
            self.assertFalse(win.table.isColumnHidden(0))
            self.assertEqual(header.visualIndex(0), header.visualIndex(4) + 1)

            # 3. Fallback when clicked in empty space (-1): unhides cleanly without crashing
            win._toggle_table_column(15, False)
            win._toggle_table_column(15, True, insert_after_col=-1)
            self.assertFalse(win.table.isColumnHidden(15))

            win.close()

    def test_audit_multiple_artists_and_suspected_filters(self):
        from PyQt6.QtCore import QSettings
        from riffle.app import FilterCriteria, MainWindow, TrackFilterProxyModel, TrackTableModel

        tracks = [
            _make_track(abs_path="/m/solo.flac", title="Solo", artist="Pink Floyd", album_artist="Pink Floyd"),
            _make_track(abs_path="/m/acdc.flac", title="Thunder", artist="AC/DC", album_artist="AC/DC"),
            _make_track(abs_path="/m/trailing.flac", title="Trail", artist="Adele;", album_artist=""),
            _make_track(abs_path="/m/multi_a.flac", title="Duet", artist="Arijit Singh; Shreya Ghoshal", album_artist=""),
            _make_track(abs_path="/m/multi_aa.flac", title="AlbumCollab", artist="Miles Davis", album_artist="Miles Davis; John Coltrane"),
            _make_track(abs_path="/m/joint_amp.flac", title="JointAmp", artist="Artist A; Artist B", album_artist="Artist A & Artist B"),
            _make_track(abs_path="/m/joint_three.flac", title="JointThree", artist="Bismil; Salim–Sulaiman; Khan Bros", album_artist="Bismil, Salim–Sulaiman & Khan Bros"),
            _make_track(abs_path="/m/feat.flac", title="FeatSong", artist="Daft Punk feat. Pharrell Williams", album_artist="Daft Punk"),
            _make_track(abs_path="/m/comma_aa.flac", title="CommaAA", artist="Sia", album_artist="Sia, Diplo"),
            _make_track(abs_path="/m/amp.flac", title="AmpSong", artist="Simon & Garfunkel", album_artist=""),
            _make_track(abs_path="/m/slash.flac", title="SlashSong", artist="Artist A / Artist B", album_artist=""),
            _make_track(abs_path="/m/times.flac", title="TimesSong", artist="Ed Sheeran × Justin Bieber", album_artist=""),
            _make_track(abs_path="/m/partial.flac", title="Partial", artist="Artist A; Artist B ft. Artist C", album_artist=""),
        ]
        model = TrackTableModel()
        model.set_tracks(tracks)
        proxy = TrackFilterProxyModel()
        proxy.setSourceModel(model)

        # Strict: Multiple Artists (2+ ';' tokens in Artist/Album Artist, or ' & ' in Album Artist)
        proxy.set_criteria(FilterCriteria(audit="Multiple Artists"))
        strict_titles = {
            model.track_at(proxy.mapToSource(proxy.index(r, 0)).row()).title
            for r in range(proxy.rowCount())
        }
        self.assertEqual(strict_titles, {"Duet", "AlbumCollab", "JointAmp", "JointThree", "Partial"})

        # Broad: Multiple Artists (Suspected)
        proxy.set_criteria(FilterCriteria(audit="Multiple Artists (Suspected)"))
        suspected_titles = {
            model.track_at(proxy.mapToSource(proxy.index(r, 0)).row()).title
            for r in range(proxy.rowCount())
        }
        self.assertEqual(suspected_titles, {"FeatSong", "CommaAA", "AmpSong", "SlashSong", "TimesSong", "Partial"})
        self.assertNotIn("JointAmp", suspected_titles)    # '&' in Album Artist accepted as clean
        self.assertNotIn("JointThree", suspected_titles)  # 'A, B & C' in Album Artist accepted as clean
        self.assertNotIn("Thunder", suspected_titles)  # AC/DC spared
        self.assertNotIn("Duet", suspected_titles)     # clean ';' split not flagged

        # Verify both options are present in MainWindow.audit_combo
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "audit_ma.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            items = [win.audit_combo.itemText(i) for i in range(win.audit_combo.count())]
            self.assertIn("Multiple Artists", items)
            self.assertIn("Multiple Artists (Suspected)", items)
            win.close()

    def test_trash_empty_path_guard_and_windows_directory_fallback(self):
        from unittest.mock import patch
        from riffle.file_ops import move_path_to_trash, restore_from_trash

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig = root / "song.flac"
            # Empty / whitespace trash_path must raise FileNotFoundError and NEVER treat '' as '.'
            with self.assertRaises(FileNotFoundError):
                restore_from_trash(orig, "")
            with self.assertRaises(FileNotFoundError):
                restore_from_trash(orig, "   ")
            self.assertFalse(orig.exists())

            # Simulated Windows directory trash delegates to _windows_move_to_trash
            orphan_dir = root / "orphan_folder"
            orphan_dir.mkdir()
            with (
                patch("riffle.file_ops.sys.platform", "win32"),
                patch("riffle.file_ops._windows_move_to_trash", return_value=True) as mock_win,
            ):
                ok, loc = move_path_to_trash(orphan_dir)
                self.assertTrue(ok)
                self.assertEqual(loc, "")
                mock_win.assert_called_once_with(orphan_dir)

    def test_sticky_edited_rows_and_refresh_filters_button(self):
        from PyQt6.QtCore import QSettings
        from riffle.app import MainWindow
        from riffle.scanner import read_track_metadata
        from riffle.tag_editor import atomic_update_track_tags

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Lib"
            lib.mkdir()
            f1 = lib / "01.wav"
            _write_silent_wav(f1, seconds=1)
            t1 = atomic_update_track_tags(
                read_track_metadata(f1, lib),
                {"artist": "Artist A feat. Artist B", "album_artist": "Artist A", "title": "Song 1"},
                lib,
            )

            settings = QSettings(str(root / "sticky.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.model.set_tracks([t1])
            win.apply_filters()

            # Initially no filter active -> refresh button disabled
            self.assertFalse(win.refresh_filters_btn.isEnabled())

            # Activate Multiple Artists (Suspected) -> song is visible
            win.audit_combo.setCurrentText("Multiple Artists (Suspected)")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertFalse(win.refresh_filters_btn.isEnabled())

            # Fix Artist to clean ';' format -> song stays pinned (does NOT vanish mid-edit)
            win._start_metadata_write([t1], "Edit Artist", tag_changes={"artist": "Artist A; Artist B"})
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertTrue(win.refresh_filters_btn.isEnabled())
            self.assertIn("1 edited song", win.refresh_filters_btn.toolTip())

            # Clicking Refresh Filters unpins and re-evaluates -> fixed song drops out cleanly
            win.refresh_filters()
            self.assertEqual(win.proxy.rowCount(), 0)
            self.assertFalse(win.refresh_filters_btn.isEnabled())

            # Pin again under a matching filter, then clear_scan -> refresh button resets cleanly
            win.audit_combo.setCurrentText("Multiple Artists")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            win.proxy.pin_visible_paths([t1.abs_path])
            win._update_refresh_filters_button()
            self.assertTrue(win.refresh_filters_btn.isEnabled())
            win.clear_scan()
            self.assertFalse(win.refresh_filters_btn.isEnabled())

            # Regression: editing the ONLY track of a selected Language must NOT reset Language to ALL
            f2 = lib / "02.wav"
            _write_silent_wav(f2, seconds=1)
            t_fr = atomic_update_track_tags(
                read_track_metadata(f1, lib),
                {"artist": "Solo A", "language": "French", "title": "Chanson"},
                lib,
            )
            t_en = atomic_update_track_tags(
                read_track_metadata(f2, lib),
                {"artist": "Solo B", "language": "English", "title": "Track Two"},
                lib,
            )
            win.clear_filters()
            win.model.set_tracks([t_fr, t_en])
            win._refresh_filter_combos_from_model(preserve_active=False)
            win.language_combo.setCurrentText("French")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)

            # Change its language from French -> English: stays pinned, Language combo stays on French
            win._start_metadata_write([t_fr], "Edit Language", tag_changes={"language": "English"})
            win.meta_worker.wait(5000)
            app.processEvents()
            self.assertEqual(win.language_combo.currentText(), "French")
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertTrue(win.refresh_filters_btn.isEnabled())

            # Clicking Refresh Filters keeps Language=French and shows 0 tracks (NOT the full list!)
            win.refresh_filters()
            self.assertEqual(win.language_combo.currentText(), "French")
            self.assertEqual(win.proxy.rowCount(), 0)
            self.assertFalse(win.refresh_filters_btn.isEnabled())

            # Clearing filters removes the now-empty "French" entry from the dropdown
            win.clear_filters()
            self.assertEqual(win.language_combo.currentText(), "ALL")
            self.assertEqual(win.language_combo.findText("French"), -1)
            self.assertEqual(win.proxy.rowCount(), 2)
            win.close()

    def test_manual_tag_revert_after_tag_to_file_keeps_session_highlight(self):
        from riffle.ui.models import TrackTableModel

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_dir = root / "OldA"
            new_dir = root / "NewA"
            old_dir.mkdir()
            new_dir.mkdir()
            old_f = old_dir / "song.flac"
            new_f = new_dir / "song.flac"
            old_f.write_bytes(b"a")

            model = TrackTableModel()
            t0 = _make_track(abs_path=str(old_f.resolve()), album_artist="OldA")
            model.set_tracks([t0])

            # 1. Edit Album Artist OldA -> NewA
            t1 = dataclasses.replace(t0, album_artist="NewA")
            model.record_session_tag_edits({t0.abs_path: {"album_artist": "OldA"}}, [(t0.abs_path, t1)])
            model.apply_updated_tracks([(t0.abs_path, t1)])
            self.assertTrue(model.is_session_edited(t1.abs_path))
            self.assertEqual(model.session_edit_original(t1.abs_path, "album_artist"), "OldA")

            # 2. Simulate Tag -> File move on disk OldA/ -> NewA/
            old_f.replace(new_f)
            model.apply_moved_paths([(t1.abs_path, new_f)], root)
            moved_trk = model.track_at(0)
            self.assertEqual(moved_trk.abs_path, str(new_f.resolve()))
            self.assertTrue(model.is_session_edited(moved_trk.abs_path))

            # 3. Manually type OldA back (while file is still in NewA/) -> MUST keep highlight!
            t2 = dataclasses.replace(moved_trk, album_artist="OldA")
            model.record_session_tag_edits(
                {moved_trk.abs_path: {"album_artist": "NewA"}},
                [(moved_trk.abs_path, t2)],
            )
            model.apply_updated_tracks([(moved_trk.abs_path, t2)])
            self.assertTrue(model.is_session_edited(t2.abs_path))
            self.assertEqual(model.session_edit_original(t2.abs_path, "album_artist"), "NewA")

            # 4. If moved back to original path OldA/ and reverted to OldA, highlight clears cleanly
            new_f.replace(old_f)
            model.apply_moved_paths([(t2.abs_path, old_f)], root)
            back_trk = model.track_at(0)
            t3 = dataclasses.replace(back_trk, album_artist="NewA")
            model.record_session_tag_edits(
                {back_trk.abs_path: {"album_artist": "OldA"}},
                [(back_trk.abs_path, t3)],
            )
            self.assertFalse(model.is_session_edited(t3.abs_path))

    def test_organizer_join_function_formats_multi_artists(self):
        from riffle.organizer import evaluate_pattern

        pat = "%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%)"

        t1 = _make_track(abs_path="/tmp/a.flac", album_artist="A. R. Rahman", album="Roja", track_num=1, title="Solo", artist="Hariharan")
        t2 = _make_track(abs_path="/tmp/b.flac", album_artist="Nadeem–Shravan", album="Phool Aur Kaante", track_num=8, title="Tumse Milne Ko Dil", artist="Alka Yagnik; Kumar Sanu")
        t3 = _make_track(abs_path="/tmp/c.flac", album_artist="A. R. Rahman", album="Rockstar", track_num=3, title="Kun Faya Kun", artist="A. R. Rahman; Javed Ali; Mohit Chauhan")
        t4 = _make_track(abs_path="/tmp/d.flac", album_artist="Various Artists", album="Mix", track_num=4, title="Collab", artist="A; B; C; D")

        self.assertEqual(
            evaluate_pattern(pat, t1, base_dir="/Music").dst,
            Path("/Music/A. R. Rahman/Roja/01 - Solo - Hariharan.flac"),
        )
        self.assertEqual(
            evaluate_pattern(pat, t2, base_dir="/Music").dst,
            Path("/Music/Nadeem–Shravan/Phool Aur Kaante/08 - Tumse Milne Ko Dil - Alka Yagnik & Kumar Sanu.flac"),
        )
        self.assertEqual(
            evaluate_pattern(pat, t3, base_dir="/Music").dst,
            Path("/Music/A. R. Rahman/Rockstar/03 - Kun Faya Kun - A. R. Rahman, Javed Ali & Mohit Chauhan.flac"),
        )
        self.assertEqual(
            evaluate_pattern(pat, t4, base_dir="/Music").dst,
            Path("/Music/Various Artists/Mix/04 - Collab - A, B, C & D.flac"),
        )

        # Single-quoted comma literals (Puddletag/Mp3tag syntax) for pure "A, B, C" output
        pat_comma = "%albumartist%/%album%/$num(%track%,2) - %title% - $replace(%artist%,; ,', ')"
        self.assertEqual(
            evaluate_pattern(pat_comma, t3, base_dir="/Music").dst,
            Path("/Music/A. R. Rahman/Rockstar/03 - Kun Faya Kun - A. R. Rahman, Javed Ali, Mohit Chauhan.flac"),
        )
        pat_join_comma = "%albumartist%/%album%/$num(%track%,2) - %title% - $join(%artist%,', ',', ')"
        self.assertEqual(
            evaluate_pattern(pat_join_comma, t3, base_dir="/Music").dst,
            Path("/Music/A. R. Rahman/Rockstar/03 - Kun Faya Kun - A. R. Rahman, Javed Ali, Mohit Chauhan.flac"),
        )

    def test_table_mouse_release_after_proxy_invalidation_does_not_crash(self):
        """Regression: TrackTableView._press_index must be QPersistentModelIndex so proxy rebuilds never SIGSEGV on mouseReleaseEvent."""
        from PyQt6.QtCore import QEvent, QItemSelectionModel, QPersistentModelIndex, QPointF
        from PyQt6.QtGui import QMouseEvent

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "press_idx.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            t1 = _make_track(abs_path="/tmp/t1.flac", title="Alpha", artist="Artist A")
            t2 = _make_track(abs_path="/tmp/t2.flac", title="Beta", artist="Artist B")
            win.model.set_tracks([t1, t2])
            win.show()
            app.processEvents()

            # Select row 0 and simulate left-button press on already-selected row 0
            idx0 = win.proxy.index(0, 1)
            win.table.selectionModel().select(
                idx0,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            rect0 = win.table.visualRect(idx0)
            pt = QPointF(rect0.center())
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            win.table.mousePressEvent(press)
            self.assertIsInstance(win.table._press_index, QPersistentModelIndex)
            self.assertTrue(win.table._pending_collapse_on_release)

            # Invalidate/rebuild the proxy model before mouseReleaseEvent (previously caused SIGSEGV)
            win.model.set_tracks([t2])
            app.processEvents()

            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            win.table.mouseReleaseEvent(release)
            self.assertFalse(win.table._pending_collapse_on_release)
            self.assertFalse(win.table._press_index.isValid())
            win.close()

    def test_repair_playlist_exact_move_map(self):
        """Tier 2: Session move map relinks completely renamed/re-tagged tracks with 100% accuracy and preserves absolute paths."""
        from riffle.playlist import (
            analyze_playlist_repair,
            save_repaired_playlist,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib = root / "Music"
            new_dir = lib / "Pink Floyd" / "The Dark Side of the Moon"
            new_dir.mkdir(parents=True)
            new_file = new_dir / "04 - Time - Pink Floyd.flac"
            new_file.write_bytes(b"fake-flac")

            old_path = str(lib / "Unsorted" / "Track01.flac")
            pl_path = root / "favs.m3u8"
            pl_path.write_text(
                f"#EXTM3U\n#EXTINF:413,Unknown - Track01\n{old_path}\n",
                encoding="utf-8",
            )

            lib_track = _make_track(
                abs_path=str(new_file.resolve()),
                rel_path="Pink Floyd/The Dark Side of the Moon/04 - Time - Pink Floyd.flac",
                title="Time",
                artist="Pink Floyd",
                album="The Dark Side of the Moon",
                duration=413,
                fmt="FLAC",
            )
            move_map = {old_path: str(new_file.resolve())}

            analysis = analyze_playlist_repair(
                pl_path, [lib_track], move_map=move_map, library_root=lib
            )
            self.assertEqual(len(analysis.entries), 1)
            self.assertEqual(analysis.entries[0].status, "moved_exact")
            self.assertEqual(analysis.entries[0].matched_track, lib_track)
            self.assertEqual(analysis.path_style, "absolute")

            decisions = {1: ("apply", lib_track)}
            stats = save_repaired_playlist(pl_path, pl_path, analysis, decisions)
            self.assertEqual(stats["repaired"], 1)
            repaired_text = pl_path.read_text(encoding="utf-8")
            self.assertIn(str(new_file.resolve()), repaired_text)
            self.assertIn("#EXTINF:413,Pink Floyd - Time", repaired_text)

    def test_repair_playlist_folder_restructure_filename_match(self):
        """Tier 3: Without move map, moving a file to a new folder with the same filename relinks via exact filename match."""
        from riffle.playlist import analyze_playlist_repair

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Music"
            new_dir = lib / "Pink Floyd" / "Wish You Were Here"
            new_dir.mkdir(parents=True)
            new_file = new_dir / "01 - Shine On.flac"
            new_file.write_bytes(b"fake")

            old_path = str(lib / "Downloads" / "Rock" / "01 - Shine On.flac")
            pl_path = root / "rock.m3u8"
            pl_path.write_text(
                f"#EXTM3U\n#EXTINF:810,Pink Floyd - Shine On\n{old_path}\n",
                encoding="utf-8",
            )

            lib_track = _make_track(
                abs_path=str(new_file.resolve()),
                rel_path="Pink Floyd/Wish You Were Here/01 - Shine On.flac",
                title="Shine On",
                artist="Pink Floyd",
                album="Wish You Were Here",
                duration=810,
                fmt="FLAC",
            )

            analysis = analyze_playlist_repair(pl_path, [lib_track], library_root=lib)
            self.assertEqual(analysis.entries[0].status, "matched_high")
            self.assertEqual(analysis.entries[0].matched_track, lib_track)
            self.assertGreaterEqual(analysis.entries[0].score, 0.95)

    def test_repair_playlist_tag_and_filename_change_fuzzy(self):
        """Tier 4: Without move map, changing both folder and filename relinks via #EXTINF + path fuzzy matching."""
        from riffle.playlist import analyze_playlist_repair

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib = root / "Music"
            new_dir = lib / "Pink Floyd" / "The Dark Side of the Moon"
            new_dir.mkdir(parents=True)
            new_file = new_dir / "04 - Time - Pink Floyd.flac"
            new_file.write_bytes(b"fake")

            other_dir = lib / "Daft Punk" / "Discovery"
            other_dir.mkdir(parents=True)
            other_file = other_dir / "01 - One More Time.flac"
            other_file.write_bytes(b"fake")

            old_path = str(lib / "Old Rock" / "Dark Side" / "04 Time.flac")
            pl_path = root / "classic.m3u8"
            pl_path.write_text(
                f"#EXTM3U\n#EXTINF:414,Pink Floyd - Time\n{old_path}\n",
                encoding="utf-8",
            )

            t_target = _make_track(
                abs_path=str(new_file.resolve()),
                rel_path="Pink Floyd/The Dark Side of the Moon/04 - Time - Pink Floyd.flac",
                title="Time",
                artist="Pink Floyd",
                album="The Dark Side of the Moon",
                duration=413,
                fmt="FLAC",
            )
            t_other = _make_track(
                abs_path=str(other_file.resolve()),
                rel_path="Daft Punk/Discovery/01 - One More Time.flac",
                title="One More Time",
                artist="Daft Punk",
                album="Discovery",
                duration=320,
                fmt="FLAC",
            )

            analysis = analyze_playlist_repair(pl_path, [t_other, t_target], library_root=lib)
            entry = analysis.entries[0]
            self.assertIn(entry.status, {"matched_high", "matched_fuzzy"})
            self.assertEqual(entry.matched_track, t_target)
            self.assertGreaterEqual(entry.score, 0.85)

    def test_repair_playlist_preserves_format_and_refreshes_extinf(self):
        """Preserves CRLF, custom phone/DAP prefix, comments, keep/remove decisions, and optional #EXTINF refresh."""
        from riffle.playlist import (
            analyze_playlist_repair,
            save_repaired_playlist,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Music"
            f1 = lib / "Artist A" / "Album 1" / "01 - KeepMe.flac"
            f2 = lib / "Artist B" / "Album 2" / "02 - MovedSong.flac"
            f1.parent.mkdir(parents=True)
            f2.parent.mkdir(parents=True)
            f1.write_bytes(b"fake1")
            f2.write_bytes(b"fake2")

            pl_path = root / "phone.m3u8"
            raw_content = (
                "#EXTM3U\r\n"
                "# Custom comment preserved\r\n"
                "#EXTINF:200,Old Typo Artist - KeepMe\r\n"
                "/storage/SD/Music/Artist A/Album 1/01 - KeepMe.flac\r\n"
                "#EXTINF:240,Artist B - MovedSong\r\n"
                "/storage/SD/Music/OldFolder/02 - MovedSong.flac\r\n"
                "#EXTINF:180,Ghost - Deleted Song\r\n"
                "/storage/SD/Music/Gone/99 - Deleted.flac\r\n"
            )
            pl_path.write_bytes(raw_content.encode("utf-8"))

            t1 = _make_track(
                abs_path=str(f1.resolve()),
                rel_path="Artist A/Album 1/01 - KeepMe.flac",
                title="KeepMe",
                artist="Artist A",
                album="Album 1",
                duration=200,
                fmt="FLAC",
            )
            t2 = _make_track(
                abs_path=str(f2.resolve()),
                rel_path="Artist B/Album 2/02 - MovedSong.flac",
                title="MovedSong",
                artist="Artist B",
                album="Album 2",
                duration=240,
                fmt="FLAC",
            )

            analysis = analyze_playlist_repair(pl_path, [t1, t2], library_root=lib)
            self.assertEqual(analysis.path_style, "custom_prefix")
            self.assertEqual(analysis.prefix, "/storage/SD/Music")
            self.assertTrue(analysis.use_crlf)
            self.assertEqual(analysis.entries[0].status, "ok")
            self.assertEqual(analysis.entries[1].status, "matched_high")
            self.assertEqual(analysis.entries[2].status, "missing")

            decisions = {
                1: ("keep", None),
                2: ("apply", t2),
                3: ("remove", None),
            }
            stats = save_repaired_playlist(
                pl_path, pl_path, analysis, decisions, refresh_extinf=True
            )
            self.assertEqual(stats["repaired"], 1)
            self.assertEqual(stats["removed"], 1)
            self.assertEqual(stats["refreshed_extinf"], 1)

            raw_after = pl_path.read_bytes()
            self.assertIn(b"\r\n", raw_after)
            text_after = raw_after.decode("utf-8")
            self.assertIn("# Custom comment preserved", text_after)
            self.assertIn("#EXTINF:200,Artist A - KeepMe", text_after)
            self.assertIn("/storage/SD/Music/Artist B/Album 2/02 - MovedSong.flac", text_after)
            self.assertNotIn("99 - Deleted.flac", text_after)

    def test_repair_playlist_rejects_mismatched_exact_filename(self):
        """Tier 3 must not auto-match a unique generic filename when #EXTINF or artist/album folders disagree."""
        from riffle.playlist import analyze_playlist_repair

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib = root / "Music"

            # 1. Exact bug report scenario: Album A/01 Intro.flac (Artist A) is gone;
            #    only Album B/01 Intro.flac (Artist B) remains in the library.
            alb_b_dir = lib / "Artist B" / "Album B"
            alb_b_dir.mkdir(parents=True)
            alb_b_file = alb_b_dir / "01 Intro.flac"
            alb_b_file.write_bytes(b"fake-b")

            t_b = _make_track(
                abs_path=str(alb_b_file.resolve()),
                rel_path="Artist B/Album B/01 Intro.flac",
                title="Intro",
                artist="Artist B",
                album="Album B",
                duration=200,
                fmt="FLAC",
            )

            pl_extinf = root / "mix.m3u8"
            pl_extinf.write_text(
                "#EXTM3U\n"
                "#EXTINF:200,Artist A - Intro\n"
                f"{lib / 'Artist A' / 'Album A' / '01 Intro.flac'}\n",
                encoding="utf-8",
            )

            analysis = analyze_playlist_repair(pl_extinf, [t_b], library_root=lib)
            entry = analysis.entries[0]
            self.assertEqual(entry.status, "missing")
            self.assertIsNone(entry.matched_track)
            self.assertLess(entry.score, 0.65)
            # Conflicting filename candidate is still kept for manual dropdown override
            self.assertEqual(len(entry.candidates), 1)
            self.assertEqual(entry.candidates[0][0], t_b)

            # 2. If Album A's file was actually renamed, Tier 3 conflict must NOT block Tier 4
            #    from finding the real Artist A track.
            alb_a_dir = lib / "Artist A" / "Album A"
            alb_a_dir.mkdir(parents=True)
            alb_a_renamed = alb_a_dir / "01 - Intro (Remastered).flac"
            alb_a_renamed.write_bytes(b"fake-a")
            t_a = _make_track(
                abs_path=str(alb_a_renamed.resolve()),
                rel_path="Artist A/Album A/01 - Intro (Remastered).flac",
                title="Intro",
                artist="Artist A",
                album="Album A",
                duration=200,
                fmt="FLAC",
            )

            analysis_renamed = analyze_playlist_repair(pl_extinf, [t_b, t_a], library_root=lib)
            entry_renamed = analysis_renamed.entries[0]
            self.assertIn(entry_renamed.status, {"matched_high", "matched_fuzzy"})
            self.assertEqual(entry_renamed.matched_track, t_a)

            # 3. Plain .m3u without #EXTINF: both artist & album folders disagree -> manual review, not auto-checked.
            pl_plain = root / "plain.m3u"
            pl_plain.write_text(
                f"{lib / 'Artist A' / 'Album A' / '01 Intro.flac'}\n",
                encoding="utf-8",
            )
            analysis_plain = analyze_playlist_repair(pl_plain, [t_b], library_root=lib)
            entry_plain = analysis_plain.entries[0]
            self.assertEqual(entry_plain.status, "matched_fuzzy")
            self.assertLess(entry_plain.score, 0.65)
            self.assertEqual(entry_plain.matched_track, t_b)

            # 4. Compatible artist variation ("feat.") on unique filename still auto-matches at 0.98.
            pl_feat = root / "feat.m3u8"
            pl_feat.write_text(
                "#EXTM3U\n"
                "#EXTINF:200,Artist B feat. Guest - Intro\n"
                f"{lib / 'OldFolder' / '01 Intro.flac'}\n",
                encoding="utf-8",
            )
            analysis_feat = analyze_playlist_repair(pl_feat, [t_b], library_root=lib)
            self.assertEqual(analysis_feat.entries[0].status, "matched_high")
            self.assertEqual(analysis_feat.entries[0].score, 0.98)
            self.assertEqual(analysis_feat.entries[0].matched_track, t_b)

            # 5. Track-number prefix in #EXTINF ("01 - Intro") must not trigger false artist conflict.
            pl_num = root / "num.m3u8"
            pl_num.write_text(
                "#EXTM3U\n"
                "#EXTINF:200,01 - Intro\n"
                f"{lib / 'OldFolder' / '01 Intro.flac'}\n",
                encoding="utf-8",
            )
            analysis_num = analyze_playlist_repair(pl_num, [t_b], library_root=lib)
            self.assertEqual(analysis_num.entries[0].status, "matched_high")
            self.assertEqual(analysis_num.entries[0].score, 0.98)
            self.assertEqual(analysis_num.entries[0].matched_track, t_b)

    def test_refresh_playlist_dialog_headless_save_and_undo(self):
        """Headless RefreshPlaylistDialog saves repaired playlist and wires into MainWindow Ctrl+Z Undo."""
        from unittest.mock import patch
        from riffle.ui.dialogs.playlists import RefreshPlaylistDialog
        from riffle.undo import PlaylistFileAction

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib = root / "Music"
            new_file = lib / "Band" / "Album" / "01 - Track.flac"
            new_file.parent.mkdir(parents=True)
            new_file.write_bytes(b"fake")

            old_path = str(lib / "Old" / "01 - Track.flac")
            pl_path = root / "mix.m3u8"
            orig_bytes = f"#EXTM3U\n#EXTINF:210,Band - Track\n{old_path}\n".encode("utf-8")
            pl_path.write_bytes(orig_bytes)

            trk = _make_track(
                abs_path=str(new_file.resolve()),
                rel_path="Band/Album/01 - Track.flac",
                title="Track",
                artist="Band",
                album="Album",
                duration=210,
                fmt="FLAC",
            )

            settings = QSettings(str(root / "repair_ui.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(lib)
            win.model.set_tracks([trk])
            win._on_tracks_moved([(old_path, new_file)])
            self.assertEqual(win._session_move_map.get(old_path), str(new_file.resolve()))

            dlg = RefreshPlaylistDialog(
                library_tracks=win.model.active_tracks(),
                library_root=win.library_root,
                settings=settings,
                move_map=win._session_move_map,
                initial_playlist_path=pl_path,
                parent=win,
            )
            if dlg.worker is not None:
                dlg.worker.wait(5000)
            app.processEvents()
            dlg.file_overwritten.connect(
                lambda p, b, a: win._record_undo(
                    PlaylistFileAction(label=f"Repair {p.name}", path=p, before_bytes=b, after_bytes=a)
                )
            )
            self.assertTrue(dlg.save_btn.isEnabled())
            with patch("riffle.ui.dialogs.playlists.QMessageBox.information"):
                dlg._save(save_as=False)
            if dlg.worker is not None:
                dlg.worker.wait(5000)
            app.processEvents()

            self.assertIn(str(new_file.resolve()), pl_path.read_text(encoding="utf-8"))
            self.assertTrue(win.undo_manager.can_undo())

            # Ctrl+Z restores exact original bytes
            win.undo_last_action()
            self.assertEqual(pl_path.read_bytes(), orig_bytes)
            dlg.close()
            win.close()

    def test_refresh_playlist_dialog_ux_extinf_only_fuzzy_first_save_and_settings(self):
        """Covers #EXTINF default ON, #EXTINF-only refresh, persisted settings, fuzzy first-time save, and Check All Valid Matches."""
        from unittest.mock import patch
        from riffle.ui.dialogs.playlists import RefreshPlaylistDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "Music"
            f_ok = lib / "Band A" / "Alb A" / "01 - Valid Song.flac"
            f_fuzzy = lib / "Pink Floyd" / "Dark Side" / "04 - Time - Pink Floyd.flac"
            f_ok.parent.mkdir(parents=True)
            f_fuzzy.parent.mkdir(parents=True)
            f_ok.write_bytes(b"a")
            f_fuzzy.write_bytes(b"b")

            t_ok = _make_track(
                abs_path=str(f_ok.resolve()),
                rel_path="Band A/Alb A/01 - Valid Song.flac",
                title="Valid Song",
                artist="Band A",
                album="Alb A",
                duration=200,
                fmt="FLAC",
            )
            t_fuzzy = _make_track(
                abs_path=str(f_fuzzy.resolve()),
                rel_path="Pink Floyd/Dark Side/04 - Time - Pink Floyd.flac",
                title="Time",
                artist="Pink Floyd",
                album="Dark Side",
                duration=413,
                fmt="FLAC",
            )

            # Entry 1: valid path but outdated #EXTINF
            # Entry 2: fuzzy match (folder & filename changed, slight artist/title variance)
            # Entry 3: truly missing
            old_fuzzy = str(lib / "Misc" / "Time_Live_Old.flac")
            old_missing = str(lib / "Gone" / "Nonexistent_Track_999.flac")
            pl_path = root / "test.m3u8"
            pl_path.write_text(
                "#EXTM3U\n"
                f"#EXTINF:200,Old Typo Band - Valid Song\n{f_ok.resolve()}\n"
                f"#EXTINF:405,Floyd - Time\n{old_fuzzy}\n"
                f"#EXTINF:180,Ghost - Totally Deleted\n{old_missing}\n",
                encoding="utf-8",
            )

            settings = QSettings(str(root / "prefs.ini"), QSettings.Format.IniFormat)
            dlg = RefreshPlaylistDialog(
                library_tracks=[t_ok, t_fuzzy],
                library_root=str(lib),
                settings=settings,
                initial_playlist_path=pl_path,
            )
            if dlg.worker is not None:
                dlg.worker.wait(5000)
            app.processEvents()

            # 1. #EXTINF refresh enabled by default & outdated #EXTINF detected
            self.assertTrue(dlg.refresh_extinf_cb.isChecked())
            self.assertTrue(dlg.analysis.entries[0].extinf_outdated)
            self.assertTrue(dlg.refresh_extinf_only_btn.isEnabled())

            # 2. Refresh #EXTINF Only updates valid #EXTINF without touching broken paths
            with patch("riffle.ui.dialogs.playlists.QMessageBox.information"):
                dlg._save(save_as=False, extinf_only=True)
            if dlg.worker is not None:
                dlg.worker.wait(5000)
            app.processEvents()
            after_ext_only = pl_path.read_text(encoding="utf-8")
            self.assertIn("#EXTINF:200,Band A - Valid Song", after_ext_only)
            self.assertIn(old_fuzzy, after_ext_only)
            self.assertIn(old_missing, after_ext_only)

            # 3. Check All Valid Matches checks fuzzy row (and skips missing row) and saves on FIRST click
            dlg._uncheck_all_rows()
            dlg._check_all_valid_matches()
            self.assertTrue(dlg._row_checks[1].isChecked())
            self.assertFalse(dlg._row_checks[2].isChecked())
            with patch("riffle.ui.dialogs.playlists.QMessageBox.information"):
                dlg._save(save_as=False, extinf_only=False)
            if dlg.worker is not None:
                dlg.worker.wait(5000)
            app.processEvents()
            after_first_save = pl_path.read_text(encoding="utf-8")
            self.assertIn(str(f_fuzzy.resolve()), after_first_save)
            self.assertIn(old_missing, after_first_save)

            # 4. Persisted settings restored on new dialog instance
            dlg.only_broken_cb.setChecked(False)
            dlg.refresh_extinf_cb.setChecked(False)
            dlg.close()

            dlg2 = RefreshPlaylistDialog(
                library_tracks=[t_ok, t_fuzzy],
                library_root=str(lib),
                settings=settings,
            )
            self.assertFalse(dlg2.only_broken_cb.isChecked())
            self.assertFalse(dlg2.refresh_extinf_cb.isChecked())
            dlg2.close()

    def test_show_crate_track_in_main_list_shortcut_and_filter_clear(self):
        """Ctrl+M / Show in Main List locates selected Crate track in main table, clearing filters if hidden."""
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "show_main.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            t1 = _make_track(abs_path="/tmp/a1.flac", title="Alpha Song", artist="Artist One")
            t2 = _make_track(abs_path="/tmp/b2.flac", title="Beta Song", artist="Artist Two")
            t_ext = _make_track(abs_path="/tmp/missing_ext.flac", title="External Song", artist="Other")
            win.model.set_tracks([t1, t2])
            win.crate_panel.add_tracks([t2, t_ext])
            win.show()
            app.processEvents()

            # 1. Shortcut is scoped to CratePanel (WidgetWithChildrenShortcut) and ignored when Crate is closed
            self.assertEqual(
                win._show_crate_in_main_shortcut.context(),
                Qt.ShortcutContext.WidgetWithChildrenShortcut,
            )
            self.assertIs(win._show_crate_in_main_shortcut.parent(), win.crate_panel)

            win.search_edit.setText("Alpha")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)

            item_t2 = win.crate_panel.tree.topLevelItem(0)
            win.crate_panel.tree.setCurrentItem(item_t2)
            item_t2.setSelected(True)

            win.crate_panel.setVisible(False)
            win.show_selected_crate_track_in_main_list()
            self.assertEqual(win.search_edit.text(), "Alpha")  # ignored while closed

            # 2. When Crate is open, Ctrl+M clears filters and selects t2
            win.crate_panel.setVisible(True)
            win.show_selected_crate_track_in_main_list()
            app.processEvents()

            self.assertEqual(win.search_edit.text(), "")
            self.assertEqual([t.abs_path for t in win.selected_tracks()], [t2.abs_path])

            # 3. Track not in main list returns False cleanly
            self.assertFalse(win.show_track_in_main_list(t_ext))

            # 4. Multi-song selection in Crate selects all found songs in main list (ignoring missing ones)
            from PyQt6.QtCore import QItemSelectionModel

            t3 = _make_track(abs_path="/tmp/c3.flac", title="Gamma Song", artist="Artist Three")
            win.model.set_tracks([t1, t2, t3])
            win.crate_panel.clear_all()
            win.crate_panel.add_tracks([t1, t_ext, t3])
            win.search_edit.setText("Alpha")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)  # t3 hidden by filter

            win.crate_panel.tree.clearSelection()
            it0 = win.crate_panel.tree.topLevelItem(0)
            it1 = win.crate_panel.tree.topLevelItem(1)
            it2 = win.crate_panel.tree.topLevelItem(2)
            it0.setSelected(True)
            it1.setSelected(True)  # t_ext (not in main list)
            it2.setSelected(True)
            win.crate_panel.tree.setCurrentItem(it2, 1, QItemSelectionModel.SelectionFlag.NoUpdate)

            win.show_selected_crate_track_in_main_list()
            app.processEvents()

            self.assertEqual(win.search_edit.text(), "")
            self.assertEqual(
                {t.abs_path for t in win.selected_tracks()},
                {t1.abs_path, t3.abs_path},
            )
            cur_main = win._track_from_proxy_index(win.table.currentIndex())
            self.assertIsNotNone(cur_main)
            self.assertEqual(cur_main.abs_path, t3.abs_path)
            self.assertIn("2 of 3", win.statusBar().currentMessage())
            self.assertIn("filters cleared", win.statusBar().currentMessage())

            # 5. Multi-song selection where none exist in main list returns False without clearing filters
            t_ext2 = _make_track(abs_path="/tmp/missing_ext2.flac", title="External Two", artist="Other")
            win.crate_panel.add_tracks([t_ext2])
            win.search_edit.setText("Alpha")
            win.apply_filters()
            self.assertFalse(win.show_tracks_in_main_list([t_ext, t_ext2]))
            self.assertEqual(win.search_edit.text(), "Alpha")
            win.close()

    def test_crate_and_main_list_spacebar_and_transport_play_pause(self):
        """Spacebar works in both Main Table and Crate; Transport Play/Pause switches to newly selected track when paused."""
        from unittest.mock import patch

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "play_sync.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            t1 = _make_track(abs_path="/tmp/m1.flac", title="Main One", artist="A")
            t2 = _make_track(abs_path="/tmp/c1.flac", title="Crate One", artist="B")
            win.model.set_tracks([t1, t2])
            win.crate_panel.add_tracks([t2])
            win.crate_panel.setVisible(True)
            win.show()
            app.processEvents()

            played: list[str] = []
            toggled: list[str] = []

            def _fake_play(trk):
                win.player_bar.current_track = trk
                played.append(trk.abs_path)

            def _fake_toggle():
                toggled.append(win.player_bar.current_track.abs_path if win.player_bar.current_track else "")

            # Select t1 in Main Table (find its sorted proxy row), t2 in Crate
            t1_proxy = win.proxy.mapFromSource(win.model.index(0, 1))
            win.table.setCurrentIndex(t1_proxy)
            c_item = win.crate_panel.tree.topLevelItem(0)
            win.crate_panel.tree.setCurrentItem(c_item)
            c_item.setSelected(True)

            with (
                patch.object(win.player_bar, "play_track", side_effect=_fake_play),
                patch.object(win.player_bar, "toggle_play_pause", side_effect=_fake_toggle),
                patch.object(win.player_bar, "is_playing", return_value=False),
            ):
                # 1. Spacebar in Crate plays Crate track and marks crate active
                win._on_crate_space_pressed()
                self.assertEqual(played[-1], t2.abs_path)
                self.assertEqual(win._last_active_list, "crate")

                # 2. Spacebar again on same Crate track toggles play/pause
                win._on_crate_space_pressed()
                self.assertEqual(toggled[-1], t2.abs_path)

                # 3. Spacebar in Main Table switches to Main track and marks table active
                win._on_space_pressed()
                self.assertEqual(played[-1], t1.abs_path)
                self.assertEqual(win._last_active_list, "table")

                # 4. Paused on Main track -> select Crate -> Transport Play switches to Crate track
                win._mark_active_list("crate")
                win._play_selected_from_active_list()
                self.assertEqual(played[-1], t2.abs_path)

                # 5. Paused on same Crate track -> Transport Play resumes it
                win._play_selected_from_active_list()
                self.assertEqual(toggled[-1], t2.abs_path)

                # 6. Crate closed -> Transport Play falls back to Main Table track
                win.crate_panel.setVisible(False)
                win._play_selected_from_active_list()
                self.assertEqual(played[-1], t1.abs_path)

                # 7. Transport buttons & sliders never steal keyboard focus (so Spacebar keeps working)
                for ctrl in (
                    win.player_bar.prev_btn,
                    win.player_bar.play_btn,
                    win.player_bar.next_btn,
                    win.player_bar.stop_btn,
                    win.player_bar.seek_slider,
                    win.player_bar.rg_btn,
                    win.player_bar.auto_next_btn,
                    win.player_bar.mute_btn,
                    win.player_bar.vol_slider,
                ):
                    self.assertEqual(ctrl.focusPolicy(), Qt.FocusPolicy.NoFocus)

            win.close()

    def test_alt_s_scrolls_to_selected_track_preserving_selection(self):
        """Alt+S / Alt+Shift+S scrolls to and cycles through selected songs in visual order without altering selection."""
        from unittest.mock import patch
        from PyQt6.QtCore import QItemSelectionModel
        from PyQt6.QtWidgets import QAbstractItemView

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "alt_s.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            tracks = [
                _make_track(abs_path=f"/tmp/s{i:02d}.flac", title=f"Song {i:02d}", artist=f"Artist {50 - i:02d}")
                for i in range(50)
            ]
            win.model.set_tracks(tracks)
            win.resize(900, 320)
            win.show()
            app.processEvents()

            # Nothing selected -> returns False
            win.table.clearSelection()
            self.assertFalse(win.scroll_to_selected_track())

            # Select 3 scattered rows (0, 20, 45)
            sel_model = win.table.selectionModel()
            sel_model.setCurrentIndex(
                win.proxy.index(0, 1),
                QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
            )
            for r in (20, 45):
                sel_model.select(
                    win.proxy.index(r, 1),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows,
                )
            selected_before = {t.abs_path for t in win.selected_tracks()}

            # Row 0 is currently in view -> Alt+S cycles to row 20, then 45, then wraps to 0
            with patch.object(win.table, "scrollTo", wraps=win.table.scrollTo) as spy_scroll:
                self.assertTrue(win.scroll_to_selected_track(1))
                self.assertEqual(win.table.currentIndex().row(), 20)
                self.assertEqual(spy_scroll.call_args[0][1], QAbstractItemView.ScrollHint.PositionAtCenter)

            app.processEvents()
            self.assertTrue(win.scroll_to_selected_track(1))
            self.assertEqual(win.table.currentIndex().row(), 45)

            app.processEvents()
            self.assertTrue(win.scroll_to_selected_track(1))
            self.assertEqual(win.table.currentIndex().row(), 0)

            # Alt+Shift+S cycles backward (0 -> 45)
            app.processEvents()
            self.assertTrue(win.scroll_to_selected_track(-1))
            self.assertEqual(win.table.currentIndex().row(), 45)

            # Multi-selection is preserved intact
            self.assertEqual({t.abs_path for t in win.selected_tracks()}, selected_before)

            # Crate cycling when Crate is focused: add 30 tracks, select rows 0, 15, 28
            win.crate_panel.setVisible(True)
            win.crate_panel.add_tracks(tracks[:30])
            tree = win.crate_panel.tree
            tree.clearSelection()
            for r in (0, 15, 28):
                tree.topLevelItem(r).setSelected(True)
            tree.setCurrentItem(tree.topLevelItem(0), 1, QItemSelectionModel.SelectionFlag.NoUpdate)
            tree.setFocus()
            app.processEvents()

            with patch.object(win, "_is_crate_focused", return_value=True):
                self.assertTrue(win.scroll_to_selected_track(1))
                self.assertEqual(tree.indexOfTopLevelItem(tree.currentItem()), 15)
                app.processEvents()
                self.assertTrue(win.scroll_to_selected_track(1))
                self.assertEqual(tree.indexOfTopLevelItem(tree.currentItem()), 28)
                app.processEvents()
                self.assertTrue(win.scroll_to_selected_track(-1))
                self.assertEqual(tree.indexOfTopLevelItem(tree.currentItem()), 15)

            crate_sel_rows = sorted({tree.indexOfTopLevelItem(it) for it in tree.selectedItems()})
            self.assertEqual(crate_sel_rows, [0, 15, 28])
            win.close()

    def test_add_to_crate_and_drag_preserve_selection_click_order(self):
        """Ctrl+Clicking songs in a custom order adds/drags them to The Crate in that exact selection sequence."""
        from PyQt6.QtCore import QItemSelectionModel

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "sel_order.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            tracks = [
                _make_track(abs_path=f"/tmp/k{i:02d}.flac", title=f"Track {i:02d}", artist="Artist")
                for i in range(10)
            ]
            win.model.set_tracks(tracks)
            win.show()
            app.processEvents()

            sel_model = win.table.selectionModel()
            # Simulate Ctrl+Click sequence: row 7 -> row 2 -> row 5 -> row 0
            click_rows = [7, 2, 5, 0]
            expected_paths = []
            for idx_pos, r in enumerate(click_rows):
                p_idx = win.proxy.index(r, 1)
                trk = win._track_from_proxy_index(p_idx)
                expected_paths.append(trk.abs_path)
                flag = (
                    QItemSelectionModel.SelectionFlag.ClearAndSelect
                    if idx_pos == 0
                    else QItemSelectionModel.SelectionFlag.Select
                ) | QItemSelectionModel.SelectionFlag.Rows
                sel_model.select(p_idx, flag)

            # Drag provider preserves click order
            self.assertEqual(win.table._selected_paths_provider(), expected_paths)

            # Add to Crate preserves click order
            win.add_selected_to_crate()
            self.assertEqual([t.abs_path for t in win.crate_panel.tracks()], expected_paths)

            # Deselecting row 2 and re-selecting it moves it to the end of selection order
            p2 = win.proxy.index(2, 1)
            sel_model.select(p2, QItemSelectionModel.SelectionFlag.Deselect | QItemSelectionModel.SelectionFlag.Rows)
            sel_model.select(p2, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            reordered_expected = [expected_paths[0], expected_paths[2], expected_paths[3], expected_paths[1]]
            self.assertEqual(
                [t.abs_path for t in win.selected_tracks_in_selection_order()],
                reordered_expected,
            )
            win.close()

    def test_alt_1_and_alt_2_focus_main_list_and_crate(self):
        """Alt+1 focuses Main Table; Alt+2 focuses Crate only when it is open."""
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "alt_1_2.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.crate_panel.setVisible(True)
            win.show()
            app.processEvents()

            # Alt+2 moves focus & active list to Crate when open
            win.focus_crate()
            self.assertEqual(win._last_active_list, "crate")

            # Alt+1 moves focus & active list back to Main Table
            win.focus_main_list()
            self.assertEqual(win._last_active_list, "table")

            # Crate hidden -> Alt+2 leaves active list on Main Table and keeps Crate hidden
            win.crate_panel.setVisible(False)
            win.focus_crate()
            self.assertEqual(win._last_active_list, "table")
            self.assertFalse(win.crate_panel.isVisible())

            # Alt+C toggles the Crate button & panel visibility
            from PyQt6.QtGui import QKeySequence

            self.assertEqual(
                win._toggle_crate_shortcut.key().toString(),
                QKeySequence("Alt+C").toString(),
            )
            was_checked = win.toggle_crate_btn.isChecked()
            win._toggle_crate_shortcut.activated.emit()
            self.assertEqual(win.toggle_crate_btn.isChecked(), not was_checked)
            self.assertEqual(win.crate_panel.isVisible(), not was_checked)
            win._toggle_crate_shortcut.activated.emit()
            self.assertEqual(win.toggle_crate_btn.isChecked(), was_checked)
            win.close()

    def test_main_table_horizontal_scroll_step_clamped(self):
        """Main table keeps ScrollPerPixel and clamps horizontal singleStep across resizes."""
        from PyQt6.QtWidgets import QAbstractItemView

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "hscroll.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.resize(1400, 800)
            win.show()
            app.processEvents()
            self.assertEqual(
                win.table.horizontalScrollMode(),
                QAbstractItemView.ScrollMode.ScrollPerPixel,
            )
            self.assertEqual(win.table.horizontalScrollBar().singleStep(), 20)
            win.resize(1800, 900)
            app.processEvents()
            self.assertEqual(win.table.horizontalScrollBar().singleStep(), 20)
            win.close()

    def test_choose_folder_preserves_loaded_main_list(self):
        """Choosing a new folder updates library_root & organize context without clearing loaded tracks."""
        from unittest.mock import patch

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "01 - Track.wav"
            _write_silent_wav(f1, seconds=1)
            other_dir = root / "OtherLib"
            other_dir.mkdir()

            settings = QSettings(str(root / "choose_folder.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            trk = read_track_metadata(f1, root)
            win.library_root = str(root)
            win.model.set_tracks([trk])
            app.processEvents()

            with patch("riffle.app.QFileDialog.getExistingDirectory", return_value=str(other_dir)):
                win.choose_folder()
            app.processEvents()

            self.assertEqual(win.library_root, str(other_dir))
            self.assertEqual(win.folder_edit.text(), str(other_dir))
            self.assertEqual(win.model.rowCount(), 1)
            win.close()

    def test_drop_playlist_file_into_crate(self):
        """Dropping a .m3u/.m3u8 file onto The Crate loads it and sets the loaded playlist bar."""
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "01 - Dropped.wav"
            _write_silent_wav(f1, seconds=1)
            pl = root / "dropped.m3u8"
            pl.write_text(f"#EXTM3U\n#EXTINF:1,Artist - Dropped\n{f1.resolve()}\n", encoding="utf-8")

            settings = QSettings(str(root / "drop_pl.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win._on_playlist_files_dropped_to_crate([pl])
            app.processEvents()

            self.assertEqual(win.crate_panel.count(), 1)
            self.assertEqual(win._loaded_crate_playlist_path, pl)
            self.assertFalse(win.crate_panel.loaded_pl_bar.isHidden())
            win.close()

    def test_foreign_prefix_zero_scan_resolution_and_notice_dialog(self):
        """Foreign playlist paths resolve against folder_edit without scanning and notify the user of the base folder."""
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox
        from riffle.playlist import load_playlist_tracks_standalone

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_lib = root / "LocalMusic"
            song = local_lib / "Pink Floyd" / "Dark Side" / "04 - Time.wav"
            song.parent.mkdir(parents=True)
            _write_silent_wav(song, seconds=1)

            pl = root / "phone.m3u8"
            pl.write_text(
                "#EXTM3U\n"
                "#EXTINF:1,Pink Floyd - Time\n"
                "/storage/emulated/0/Music/Pink Floyd/Dark Side/04 - Time.wav\n",
                encoding="utf-8",
            )

            # 1. Core zero-scan resolution
            info: dict = {}
            loaded, disk_n, offline_n = load_playlist_tracks_standalone(
                pl, library_tracks=[], fallback_base_dir=local_lib, resolution_info=info
            )
            self.assertEqual(len(loaded), 1)
            self.assertEqual(disk_n, 1)
            self.assertEqual(offline_n, 0)
            self.assertEqual(Path(loaded[0].abs_path).resolve(), song.resolve())
            self.assertEqual(info["remapped_count"], 1)
            self.assertEqual(Path(info["base_dir"]).resolve(), local_lib.resolve())

            # 2. Dropping onto empty Main List triggers notice dialog showing local_lib and loads the real track
            settings = QSettings(str(root / "foreign_drop.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.folder_edit.setText(str(local_lib))
            dialog_texts: list[str] = []

            def _fake_exec(box_self):
                dialog_texts.append(box_self.text())
                box_self.setProperty("_test_ok", True)
                # Simulate clicking default Continue button
                for b in box_self.buttons():
                    if b.text() == "Continue":
                        box_self._clicked_override = b
                        break
                return 0

            with (
                patch.object(QMessageBox, "exec", new=_fake_exec),
                patch.object(
                    QMessageBox,
                    "clickedButton",
                    new=lambda b_self: getattr(b_self, "_clicked_override", None),
                ),
            ):
                win.on_files_dropped_to_table([pl])
                app.processEvents()

            self.assertEqual(len(dialog_texts), 1)
            self.assertIn(str(local_lib.resolve()), dialog_texts[0])
            self.assertEqual(win.model.rowCount(), 1)
            self.assertEqual(Path(win.model.active_tracks()[0].abs_path).resolve(), song.resolve())
            win.close()

    def test_audit_fixes_crate_active_foreign_retry_selection_order_and_root_prefix(self):
        """Regression tests for the 4 audit fixes: Crate active row, foreign 0-match retry, selection order remap/clear, and bare '/' saved prefix."""
        from unittest.mock import patch
        from PyQt6.QtCore import QItemSelectionModel
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        from riffle.ui.dialogs.playlists import PlaylistPathEditorDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_lib = root / "LocalLib"
            empty_dir = root / "EmptyDir"
            local_lib.mkdir()
            empty_dir.mkdir()

            f1 = local_lib / "01 - Alpha.wav"
            f2 = local_lib / "02 - Beta.wav"
            f3 = local_lib / "03 - Gamma.wav"
            for f in (f1, f2, f3):
                _write_silent_wav(f, seconds=1)

            t1 = read_track_metadata(f1, local_lib)
            t2 = read_track_metadata(f2, local_lib)
            t3 = read_track_metadata(f3, local_lib)

            settings = QSettings(str(root / "audit.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.library_root = str(local_lib)
            win.model.set_tracks([t1, t2, t3])
            win.crate_panel.add_tracks([t1, t2, t3])

            # 1. Crate active-row preference when multiple rows are selected
            it0 = win.crate_panel.tree.topLevelItem(0)
            it1 = win.crate_panel.tree.topLevelItem(1)
            it2 = win.crate_panel.tree.topLevelItem(2)
            it0.setSelected(True)
            it1.setSelected(True)
            it2.setSelected(True)
            win.crate_panel.tree.setCurrentItem(it1, 1, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.assertEqual(win._selected_crate_track().abs_path, t2.abs_path)
            emitted: list[list[str]] = []
            win.crate_panel.show_in_main_list_requested.connect(
                lambda trks: emitted.append([t.abs_path for t in trks])
            )
            win.crate_panel._emit_show_selected_in_main()
            self.assertEqual(emitted, [[t1.abs_path, t2.abs_path, t3.abs_path]])
            self.assertEqual(
                {t.abs_path for t in win.selected_tracks()},
                {t1.abs_path, t2.abs_path, t3.abs_path},
            )
            cur_trk = win._track_from_proxy_index(win.table.currentIndex())
            self.assertIsNotNone(cur_trk)
            self.assertEqual(cur_trk.abs_path, t2.abs_path)

            # 2. Foreign playlist Choose Different Folder -> 0 matches keeps dialog open instead of silent load
            pl = root / "foreign.m3u8"
            pl.write_text(
                "#EXTM3U\n/storage/emulated/0/Music/01 - Alpha.wav\n",
                encoding="utf-8",
            )
            win.folder_edit.setText(str(local_lib))
            win.library_root = ""
            win.model.set_tracks([])
            seen_dialogs: list[str] = []

            def _fake_exec(box_self):
                seen_dialogs.append(box_self.text())
                target_label = "Choose Different Folder..." if len(seen_dialogs) == 1 else "Cancel"
                for b in box_self.buttons():
                    if b.text() == target_label:
                        box_self._clicked_override = b
                        break
                return 0

            with (
                patch.object(QMessageBox, "exec", new=_fake_exec),
                patch.object(
                    QMessageBox,
                    "clickedButton",
                    new=lambda b_self: getattr(b_self, "_clicked_override", None),
                ),
                patch.object(QFileDialog, "getExistingDirectory", return_value=str(empty_dir)),
            ):
                res = win._load_playlist_with_foreign_notice(pl)
            self.assertIsNone(res)
            self.assertEqual(len(seen_dialogs), 2)
            self.assertIn("Resolved <b>0</b> song(s)", seen_dialogs[1])

            # 3. _selection_order remapped on _on_tracks_moved and cleared on clear_scan / on_scan_finished
            win.library_root = str(local_lib)
            win.model.set_tracks([t1, t2])
            win._selection_order = [t2.abs_path, t1.abs_path]
            f2_new = local_lib / "02 - Beta Renamed.wav"
            f2.rename(f2_new)
            win._on_tracks_moved([(t2.abs_path, f2_new)])
            self.assertEqual(win._selection_order, [str(f2_new.resolve()), t1.abs_path])
            win.clear_scan()
            self.assertEqual(win._selection_order, [])
            win._selection_order = [t1.abs_path]
            win.on_scan_finished([t1])
            self.assertEqual(win._selection_order, [])
            win.close()

            # 4. Bare '/' in recent_prefixes must NOT override auto-detected common_prefix
            pl_linux = root / "linux.m3u8"
            pl_linux.write_text(
                "#EXTM3U\n"
                "/home/pavel/Music/ArtistA/01.flac\n"
                "/home/pavel/Music/ArtistB/02.flac\n",
                encoding="utf-8",
            )
            ed_settings = QSettings(str(root / "ed_root.ini"), QSettings.Format.IniFormat)
            ed_settings.setValue("recent_prefixes", ["/"])
            ed_settings.sync()
            dlg = PlaylistPathEditorDialog(settings=ed_settings)
            dlg.load_playlist(pl_linux)
            self.assertEqual(dlg._current_old_prefix(), "/home/pavel/Music")
            dlg.close()

    def test_tag_lookup_rules_normalizer_and_prompt_compiler(self):
        """TagLookupRules normalizer enforces all flexible per-field options and compiles Gemini prompt instructions."""
        from riffle.tag_lookup import (
            LookupCandidate,
            TagLookupRules,
            normalize_candidate_for_riffle,
            normalize_date_string,
        )

        # 1. Protected bands & Style 1 vs Style 2 feat.
        cand_collab = LookupCandidate(
            source="MusicBrainz",
            title="01 - Get Lucky (feat. Pharrell Williams) [320kbps] (Official Audio)",
            artists=["Daft Punk"],
            album_artist="Daft Punk",
            album="Random Access Memories",
            composers=["Thomas Bangalter", "Guy-Manuel de Homem-Christo"],
            genres=["Electronic", "Hip Hop"],
            languages=["eng"],
            original_date="2013-04-19",
            release_date="2023-05-12",
            track_num=8,
            track_total=13,
            disc_num=1,
            disc_total=1,
        )
        r_default = TagLookupRules()
        norm1 = normalize_candidate_for_riffle(cand_collab, r_default)
        self.assertEqual(norm1["title"], "Get Lucky")
        self.assertEqual(norm1["artist"], "Daft Punk; Pharrell Williams")
        self.assertEqual(norm1["album_artist"], "Daft Punk")
        self.assertEqual(norm1["date"], "2013-04-19")
        self.assertEqual(norm1["genre"], "Electronic; Hip-Hop")
        self.assertEqual(norm1["language"], "English")
        self.assertEqual(norm1["track_num"], "8/13")
        self.assertEqual(norm1["disc_num"], "")

        # Style 2 + Remaster + Year Only + Composer in Artist Always
        r_custom = TagLookupRules(
            feat_style="title",
            composer_in_artist="always",
            date_source="remaster",
            date_format="year_only",
            custom_gemini_rules="Prefer Bangla Natok album titles.",
        )
        norm2 = normalize_candidate_for_riffle(cand_collab, r_custom)
        self.assertEqual(norm2["title"], "Get Lucky (feat. Pharrell Williams)")
        self.assertEqual(
            norm2["artist"],
            "Daft Punk; Thomas Bangalter; Guy-Manuel de Homem-Christo",
        )
        self.assertEqual(norm2["date"], "2023")
        prompt_txt = r_custom.to_gemini_instructions()
        self.assertIn("Style 2", prompt_txt)
        self.assertIn("Prefer Bangla Natok album titles.", prompt_txt)

        # 2. Protected bands & Jr. suffix never split
        cand_bands = LookupCandidate(
            source="iTunes",
            title="Just the Two of Us",
            artists=["Grover Washington, Jr. & Bill Withers", "Simon & Garfunkel", "AC/DC", "Earth, Wind & Fire"],
        )
        norm_b = normalize_candidate_for_riffle(cand_bands, r_default)
        self.assertEqual(
            norm_b["artist"],
            "Grover Washington, Jr.; Bill Withers; Simon & Garfunkel; AC/DC; Earth, Wind & Fire",
        )

        # 3. Single-composer OST vs Multi-composer OST Album Artist rules + Soundtrack sub-genre + Bengali label
        cand_ost1 = LookupCandidate(
            source="Gemini (Google Search)",
            title="Phir Se Ud Chala",
            artists=["Mohit Chauhan"],
            album_artist="Various Artists",
            album="Rockstar (Original Motion Picture Soundtrack)",
            composers=["A. R. Rahman"],
            genres=["Original Motion Picture Soundtrack"],
            languages=["hin"],
            original_date="2011-09-30",
            is_soundtrack=True,
            soundtrack_kind="film",
        )
        o1 = normalize_candidate_for_riffle(cand_ost1, TagLookupRules(ost_single_album_artist="composer"))
        self.assertEqual(o1["album_artist"], "A. R. Rahman")
        self.assertEqual(o1["album"], "Rockstar")
        self.assertEqual(o1["genre"], "Soundtrack; Bollywood")

        o1_va = normalize_candidate_for_riffle(
            cand_ost1, TagLookupRules(ost_single_album_artist="various_artists", soundtrack_subgenre=False)
        )
        self.assertEqual(o1_va["album_artist"], "Various Artists")
        self.assertEqual(o1_va["genre"], "Soundtrack")

        cand_ost_multi = LookupCandidate(
            source="Gemini (Google Search)",
            title="Bhalobashi",
            artists=["Tahsan"],
            album="Moner Manush (Original Motion Picture Soundtrack)",
            composers=["Habib Wahid", "Fuad Almuqtadir"],
            genres=["Soundtrack"],
            languages=["ben"],
            is_soundtrack=True,
            soundtrack_kind="drama",
        )
        om_va = normalize_candidate_for_riffle(cand_ost_multi, TagLookupRules(ost_multi_album_artist="various_artists"))
        self.assertEqual(om_va["album_artist"], "Various Artists")
        self.assertEqual(om_va["language"], "Bangla")
        self.assertEqual(om_va["genre"], "Soundtrack; Bangla")

        om_joint = normalize_candidate_for_riffle(
            cand_ost_multi, TagLookupRules(ost_multi_album_artist="joint_3", bengali_name="Bengali")
        )
        self.assertEqual(om_joint["album_artist"], "Habib Wahid & Fuad Almuqtadir")
        self.assertEqual(om_joint["language"], "Bengali")

        # 3b. Multi-composer OST where THIS single track has only 1 composer (e.g. Ajogyo 2024)
        cand_ost_multi_single_track = LookupCandidate(
            source="Gemini (Google Search)",
            title="Ajogyo Ami",
            artists=["Anupam Roy"],
            album_artist="Various Artists",
            album="Ajogyo",
            composers=["Anupam Roy"],
            album_composers=["Anupam Roy", "Indraadip Dasgupta", "Ranajoy Bhattacharjee"],
            genres=["Soundtrack"],
            languages=["Bengali"],
            original_date="2024-06-06",
            is_soundtrack=True,
            is_multi_composer_ost=True,
            soundtrack_kind="film",
        )
        om_st_va = normalize_candidate_for_riffle(
            cand_ost_multi_single_track, TagLookupRules(ost_single_album_artist="composer", ost_multi_album_artist="various_artists")
        )
        self.assertEqual(om_st_va["album_artist"], "Various Artists")
        self.assertEqual(om_st_va["composer"], "Anupam Roy")

        om_st_joint = normalize_candidate_for_riffle(
            cand_ost_multi_single_track, TagLookupRules(ost_multi_album_artist="joint_3")
        )
        self.assertEqual(om_st_joint["album_artist"], "Anupam Roy, Indraadip Dasgupta & Ranajoy Bhattacharjee")

        # Multi-composer OST flag respected even when album_composers list is omitted
        cand_ost_flag_only = LookupCandidate(
            source="Gemini (Google Search)",
            title="Ajogyo Ami",
            artists=["Anupam Roy"],
            album_artist="Various Artists",
            album="Ajogyo",
            composers=["Anupam Roy"],
            genres=["Soundtrack"],
            languages=["Bengali"],
            is_soundtrack=True,
            is_multi_composer_ost=True,
            soundtrack_kind="film",
        )
        om_flag = normalize_candidate_for_riffle(
            cand_ost_flag_only, TagLookupRules(ost_single_album_artist="composer", ost_multi_album_artist="various_artists")
        )
        self.assertEqual(om_flag["album_artist"], "Various Artists")

        # Prompt & JSON parser carry album-level OST composer fields
        inst_text = TagLookupRules().to_gemini_instructions()
        self.assertIn("is_multi_composer_ost", inst_text)
        self.assertIn("album_composers", inst_text)

        # 4. Invalid date placeholders rejected cleanly & QSettings roundtrip
        self.assertEqual(normalize_date_string("1973-00-00"), "1973")
        self.assertEqual(normalize_date_string("1973-03-01", year_only=True), "1973")
        with tempfile.TemporaryDirectory() as tmp:
            s = QSettings(str(Path(tmp) / "rules.ini"), QSettings.Format.IniFormat)
            r_custom.to_settings(s)
            s.sync()
            loaded = TagLookupRules.from_settings(s)
            self.assertEqual(loaded.feat_style, "title")
            self.assertEqual(loaded.composer_in_artist, "always")
            self.assertEqual(loaded.date_source, "remaster")
            self.assertEqual(loaded.date_format, "year_only")
            self.assertEqual(loaded.custom_gemini_rules, "Prefer Bangla Natok album titles.")

            # 5. Custom rule presets save / load / delete (never storing API key)
            from riffle.tag_lookup import (
                delete_custom_rule_preset,
                load_custom_rule_presets,
                save_custom_rule_preset,
            )

            r_with_key = TagLookupRules(
                feat_style="title",
                ost_single_album_artist="various_artists",
                date_format="year_only",
                custom_gemini_rules="Bangla Natok rules",
                gemini_api_key="secret-key-123",
            )
            save_custom_rule_preset(s, "My OST Preset", r_with_key)
            presets_map = load_custom_rule_presets(s)
            self.assertIn("My OST Preset", presets_map)
            self.assertNotIn("gemini_api_key", presets_map["My OST Preset"])
            restored = TagLookupRules.from_preset_dict(
                presets_map["My OST Preset"], base=TagLookupRules(gemini_api_key="keep-me")
            )
            self.assertEqual(restored.feat_style, "title")
            self.assertEqual(restored.ost_single_album_artist, "various_artists")
            self.assertEqual(restored.date_format, "year_only")
            self.assertEqual(restored.custom_gemini_rules, "Bangla Natok rules")
            self.assertEqual(restored.gemini_api_key, "keep-me")

            # Headless TagLookupRulesDialog auto-detects matching preset, switches to Custom (Unsaved) on edit, and loads on selection
            from riffle.ui.dialogs.tag_lookup import TagLookupRulesDialog

            app = QApplication.instance() or QApplication([])
            rdlg = TagLookupRulesDialog(restored, settings=s)
            self.assertEqual(rdlg.preset_combo.currentData(), "custom:My OST Preset")
            self.assertTrue(rdlg.del_preset_btn.isEnabled())
            # Editing any control flips preset_combo to "unsaved"
            rdlg.date_format_combo.setCurrentIndex(0)  # full
            self.assertEqual(rdlg.preset_combo.currentData(), "unsaved")
            self.assertFalse(rdlg.del_preset_btn.isEnabled())
            # Selecting a built-in preset loads it immediately without an extra Load button
            rdlg.preset_combo.setCurrentIndex(2)  # builtin:minimal
            rdlg._on_preset_activated(2)
            self.assertEqual(rdlg.rules().date_format, "year_only")
            self.assertEqual(rdlg.rules().custom_gemini_rules, "")
            self.assertEqual(rdlg.rules().gemini_api_key, "keep-me")
            rdlg.close()

            delete_custom_rule_preset(s, "My OST Preset")
            self.assertNotIn("My OST Preset", load_custom_rule_presets(s))

    def test_tag_lookup_messy_filename_and_providers_mocked(self):
        """Deep filename parser, Free DB parsers, Gemini single/album JSON, and Hybrid merge work offline."""
        import json
        from unittest.mock import patch
        import riffle.tag_lookup as tl

        # 1. Messy filename & blank tags
        messy = _make_track(
            abs_path="/tmp/Downloads/03_Arijit_Singh_-_Tum_Hi_Ho_(Aashiqui_2)_320kbps_[PagalWorld].mp3",
            title="Track 03",
            artist="Unknown Artist",
            album="",
            duration=262,
        )
        t_h, a_h, alb_h, used_fn = tl.build_track_query_hints(messy)
        self.assertTrue(used_fn)
        self.assertEqual(t_h, "Tum Hi Ho")
        self.assertEqual(a_h, "Arijit Singh")
        self.assertEqual(alb_h, "Aashiqui 2")

        # 2. Mocked MusicBrainz + iTunes + Deezer + Gemini Hybrid merge
        mb_payload = {
            "recordings": [
                {
                    "title": "Time",
                    "length": 413000,
                    "artist-credit": [{"name": "Pink Floyd"}],
                    "tags": [{"name": "progressive rock"}],
                    "releases": [
                        {
                            "id": "rel-1",
                            "title": "The Dark Side of the Moon (2011 Remaster)",
                            "date": "2011-09-26",
                            "disambiguation": "2011 Remaster",
                            "text-representation": {"language": "eng"},
                            "artist-credit": [{"name": "Pink Floyd"}],
                            "release-group": {
                                "id": "rg-1",
                                "first-release-date": "1973-03-01",
                                "secondary-types": [],
                            },
                            "media": [{"position": 1, "track-count": 10, "track": [{"number": "4"}]}],
                        }
                    ],
                }
            ]
        }
        it_payload = {
            "results": [
                {
                    "trackName": "Time",
                    "artistName": "Pink Floyd",
                    "collectionArtistName": "Pink Floyd",
                    "collectionName": "The Dark Side of the Moon",
                    "releaseDate": "1973-03-01T08:00:00Z",
                    "primaryGenreName": "Rock",
                    "trackNumber": 4,
                    "trackCount": 10,
                    "discNumber": 1,
                    "discCount": 1,
                    "trackTimeMillis": 413000,
                    "artworkUrl100": "https://is1-ssl.mzstatic.com/image/thumb/100x100bb.jpg",
                }
            ]
        }
        dz_payload = {"data": []}
        gem_payload = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "title": "Time",
                                        "artists": ["Pink Floyd"],
                                        "album_artist": "Pink Floyd",
                                        "album": "The Dark Side of the Moon",
                                        "composers": ["David Gilmour", "Nick Mason", "Roger Waters", "Richard Wright"],
                                        "genres": ["Progressive Rock", "Rock"],
                                        "languages": ["English"],
                                        "original_date": "1973-03-01",
                                        "release_date": "2011-09-26",
                                        "is_remaster": True,
                                        "track_num": 4,
                                        "track_total": 10,
                                        "confidence": 98,
                                        "notes": "Verified original 1973 release",
                                    }
                                )
                            }
                        ]
                    },
                    "groundingMetadata": {
                        "groundingChunks": [{"web": {"title": "Wikipedia"}}]
                    },
                }
            ]
        }

        def _fake_get(url, headers=None, timeout=12.0):
            if "musicbrainz.org" in url:
                return mb_payload
            if "itunes.apple.com" in url:
                return it_payload
            if "api.deezer.com" in url:
                return dz_payload
            return {}

        trk = _make_track(
            abs_path="/tmp/time.flac",
            title="Time",
            artist="Pink Floyd",
            album="The Dark Side of the Moon",
            duration=413,
        )
        rules = tl.TagLookupRules(gemini_api_key="test-key", gemini_model="gemini-2.5-flash")
        with (
            patch.object(tl, "_http_get_json", side_effect=_fake_get),
            patch.object(tl, "_http_post_json", return_value=gem_payload),
            patch.object(tl, "_mb_rate_limit", return_value=None),
        ):
            res = tl.lookup_single_track(trk, source="hybrid", rules=rules)
            self.assertTrue(res.candidates)
            best = res.active_candidate()
            self.assertIsNotNone(best)
            self.assertEqual(best.original_date, "1973-03-01")
            self.assertEqual(best.release_date, "2011-09-26")
            self.assertIn("David Gilmour", best.composers)
            self.assertIn("1200x1200bb.jpg", best.cover_url)

        # 3. list_gemini_models filters generateContent gemini-* models & sorts newest first
        models_payload = {
            "models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3-flash-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.1-pro-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-2.5-pro-preview-tts", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            ]
        }
        with patch.object(tl, "_http_get_json", return_value=models_payload):
            live_models = tl.list_gemini_models("test-key")
            self.assertEqual(
                live_models,
                ["gemini-3.1-pro-preview", "gemini-3-flash-preview", "gemini-2.5-flash"],
            )

        # 4. MusicBrainz work-level detail enrichment populates composer & work language in Free-DB-only mode
        mb_search_only = {
            "recordings": [
                {
                    "id": "rec-mb-123",
                    "title": "Kun Faya Kun",
                    "length": 470000,
                    "artist-credit": [{"name": "A. R. Rahman"}, {"name": "Javed Ali"}, {"name": "Mohit Chauhan"}],
                    "releases": [
                        {
                            "id": "rel-rockstar",
                            "title": "Rockstar",
                            "date": "2011-09-30",
                            "release-group": {
                                "id": "rg-rockstar",
                                "first-release-date": "2011-09-30",
                                "secondary-types": ["Soundtrack"],
                            },
                        }
                    ],
                }
            ]
        }
        mb_detail_payload = {
            "id": "rec-mb-123",
            "relations": [
                {
                    "type": "performance",
                    "work": {
                        "languages": ["hin", "urd"],
                        "relations": [
                            {"type": "composer", "artist": {"name": "A. R. Rahman"}}
                        ],
                    },
                }
            ],
        }

        def _fake_mb_get(url, headers=None, timeout=12.0):
            if "/ws/2/recording/rec-mb-123" in url:
                return mb_detail_payload
            if "musicbrainz.org" in url:
                return mb_search_only
            return {}

        trk_ost = _make_track(
            abs_path="/tmp/kun_faya_kun.flac",
            title="Kun Faya Kun",
            artist="A. R. Rahman; Javed Ali; Mohit Chauhan",
            album="Rockstar",
            duration=470,
        )
        with (
            patch.object(tl, "_http_get_json", side_effect=_fake_mb_get),
            patch.object(tl, "_mb_rate_limit", return_value=None),
        ):
            res_mb = tl.lookup_single_track(trk_ost, source="musicbrainz", rules=tl.TagLookupRules())
            self.assertTrue(res_mb.candidates)
            c0 = res_mb.active_candidate()
            self.assertEqual(c0.composers, ["A. R. Rahman"])
            self.assertEqual(c0.languages, ["hin", "urd"])
            norm_ost = tl.normalize_candidate_for_riffle(c0, tl.TagLookupRules())
            self.assertEqual(norm_ost["composer"], "A. R. Rahman")
            self.assertEqual(norm_ost["album_artist"], "A. R. Rahman")
            self.assertEqual(norm_ost["language"], "Hindi; Urdu")

        # 5. Gemini 429 quota fallback: grounding fallback & automatic fallback to flash-lite model
        import io
        import urllib.error

        calls: list[tuple[str, bool]] = []

        def _fake_post_fallback(url, payload, headers=None, timeout=25.0):
            has_search = bool(payload.get("tools"))
            calls.append((url, has_search))
            if "gemini-3-flash-preview" in url:
                raise urllib.error.HTTPError(
                    url,
                    429,
                    "Too Many Requests",
                    {},
                    io.BytesIO(b'{"error":{"message":"Quota exceeded, limit: 0"}}'),
                )
            if "gemini-2.5-flash-lite" in url and has_search:
                raise urllib.error.HTTPError(
                    url,
                    429,
                    "Too Many Requests",
                    {},
                    io.BytesIO(b'{"error":{"message":"Search grounding quota exceeded, limit: 0"}}'),
                )
            return {
                "candidates": [
                    {"content": {"parts": [{"text": '{"ok": true}'}]}}
                ]
            }

        with patch.object(tl, "_http_post_json", side_effect=_fake_post_fallback):
            text_fb, meta_fb = tl._call_gemini_api(
                "test", api_key="k", model="gemini-3-flash-preview", use_search=True
            )
            self.assertIn('"ok": true', text_fb)
            self.assertIn("fallback:gemini-2.5-flash-lite", meta_fb)
            self.assertIn("no-search-fallback", meta_fb)
            self.assertTrue(len(calls) >= 3)

        # 6. Original Album release date preferred over earlier pre-release Single; Single used only if single-only
        mb_single_and_album = {
            "recordings": [
                {
                    "id": "rec-sa",
                    "title": "Lead Single Track",
                    "length": 210000,
                    "artist-credit": [{"name": "Artist X"}],
                    "releases": [
                        {
                            "id": "rel-single",
                            "title": "Lead Single Track",
                            "date": "2023-11-10",
                            "release-group": {
                                "id": "rg-single",
                                "primary-type": "Single",
                                "first-release-date": "2023-11-10",
                            },
                        },
                        {
                            "id": "rel-album",
                            "title": "Full Studio Album",
                            "date": "2024-02-16",
                            "release-group": {
                                "id": "rg-album",
                                "primary-type": "Album",
                                "first-release-date": "2024-02-16",
                            },
                        },
                    ],
                }
            ]
        }
        cands_sa = tl.parse_musicbrainz_recordings(mb_single_and_album, "Lead Single Track", "Artist X")
        self.assertEqual(cands_sa[0].album, "Full Studio Album")
        self.assertEqual(cands_sa[0].original_date, "2024-02-16")

        mb_single_only = {
            "recordings": [
                {
                    "id": "rec-so",
                    "title": "Loose Single",
                    "length": 200000,
                    "artist-credit": [{"name": "Artist Y"}],
                    "releases": [
                        {
                            "id": "rel-so",
                            "title": "Loose Single",
                            "date": "2023-11-10",
                            "release-group": {
                                "id": "rg-so",
                                "primary-type": "Single",
                                "first-release-date": "2023-11-10",
                            },
                        }
                    ],
                }
            ]
        }
        cands_so = tl.parse_musicbrainz_recordings(mb_single_only, "Loose Single", "Artist Y")
        self.assertEqual(cands_so[0].original_date, "2023-11-10")
        self.assertIn("ALBUM the song belongs to", tl.TagLookupRules().to_gemini_instructions())

    def test_tag_lookup_dialog_single_field_rules_atomic_write_and_compound_undo(self):
        """TagLookupDialog obeys active rules in single-field & full modes, writes tags+cover atomically, and Ctrl+Z restores both."""
        from PyQt6.QtGui import QImage
        from PyQt6.QtCore import QBuffer, QIODevice
        from riffle.tag_editor import extract_track_artwork, prepare_artwork_payload_from_bytes
        from riffle.tag_lookup import (
            LookupCandidate,
            TagLookupRules,
            TrackLookupResult,
            normalize_candidate_for_riffle,
        )
        from riffle.ui.dialogs.tag_lookup import TagLookupDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_path = root / "04 - Time.wav"
            _write_silent_wav(wav_path, seconds=1)
            # Write initial tags to disk
            t0 = read_track_metadata(wav_path, root)
            t0 = atomic_update_track_tags(
                t0,
                {
                    "title": "Time (Old)",
                    "artist": "Pink Floyd",
                    "album_artist": "Pink Floyd",
                    "date": "2011",
                    "track_num": "4/10",
                },
                root,
            )

            settings = QSettings(str(root / "lookup_ui.ini"), QSettings.Format.IniFormat)
            TagLookupRules(date_source="original", date_format="full").to_settings(settings)

            cand = LookupCandidate(
                source="Gemini (Google Search)",
                score=97.0,
                title="Time",
                artists=["Pink Floyd"],
                album_artist="Pink Floyd",
                album="The Dark Side of the Moon",
                composers=["Roger Waters"],
                genres=["Progressive Rock"],
                languages=["English"],
                original_date="1973-03-01",
                release_date="2011-09-26",
                track_num=4,
                track_total=10,
                cover_url="https://example.test/cover.jpg",
            )
            res = TrackLookupResult(track=t0, query="Pink Floyd - Time", candidates=[cand], selected_idx=0)

            # 1. Single-field focus mode ("date") obeys active rules AND live toggles (and does not auto-start by default)!
            dlg_single = TagLookupDialog([t0], settings=settings, focus_field="date", auto_start=True)
            self.assertFalse(dlg_single.auto_start_chk.isChecked())
            self.assertIsNone(dlg_single._worker)
            dlg_single.apply_lookup_results([res])
            tag_ch, cov_rows = dlg_single._compute_pending_changes()
            self.assertEqual(tag_ch, {t0.abs_path: {"date": "1973-03-01"}})
            self.assertEqual(cov_rows, [])

            # Toggle Date Format -> YYYY live (no network)
            dlg_single._rules.date_format = "year_only"
            dlg_single.reapply_rules()
            tag_ch2, _ = dlg_single._compute_pending_changes()
            self.assertEqual(tag_ch2, {t0.abs_path: {"date": "1973"}})

            # Toggle Date Source -> Remaster + Full Date live
            dlg_single._rules.date_source = "remaster"
            dlg_single._rules.date_format = "full"
            dlg_single.reapply_rules()
            tag_ch3, _ = dlg_single._compute_pending_changes()
            self.assertEqual(tag_ch3, {t0.abs_path: {"date": "2011-09-26"}})
            # query_edit must remain empty (placeholder only) so Lookup / Re-Run doesn't pollute query_override
            self.assertEqual(dlg_single.query_edit.text(), "")
            dlg_single.close()

            # 1b. Bidirectional in-memory rule switching on Gemini candidate with featured_artists & album_artists
            cand_bi = LookupCandidate(
                source="Gemini (Google Search)",
                score=96.0,
                title="Get Lucky",
                artists=["Daft Punk"],
                featured_artists=["Pharrell Williams"],
                album_artist="Various Artists",
                album_artists=["Daft Punk", "Nile Rodgers"],
                album="Random Access Memories",
                original_date="2013-04-19",
            )
            n_s1 = normalize_candidate_for_riffle(
                cand_bi, TagLookupRules(feat_style="artist", joint_album_artist="natural")
            )
            self.assertEqual(n_s1["title"], "Get Lucky")
            self.assertEqual(n_s1["artist"], "Daft Punk; Pharrell Williams")
            self.assertEqual(n_s1["album_artist"], "Daft Punk & Nile Rodgers")

            n_s2 = normalize_candidate_for_riffle(
                cand_bi, TagLookupRules(feat_style="title", joint_album_artist="semicolon")
            )
            self.assertEqual(n_s2["title"], "Get Lucky (feat. Pharrell Williams)")
            self.assertEqual(n_s2["artist"], "Daft Punk")
            self.assertEqual(n_s2["album_artist"], "Daft Punk; Nile Rodgers")

            # 1c. Track # & Disc # format rules & preserve-existing-total guard (never downgrade 3/10 -> 3)
            trk_with_totals = _make_track(
                abs_path="/tmp/t3.flac", title="Song 3", track_num=3, track_total=10, disc_num=1, disc_total=2
            )
            cand_no_totals = LookupCandidate(
                source="Deezer", title="Song 3", artists=["A"], track_num=3, track_total=None, disc_num=1, disc_total=None
            )
            n_pres = normalize_candidate_for_riffle(
                cand_no_totals, TagLookupRules(track_disc_format="with_total"), current_track=trk_with_totals
            )
            self.assertEqual(n_pres["track_num"], "3/10")
            self.assertEqual(n_pres["disc_num"], "1/2")

            n_num = normalize_candidate_for_riffle(
                cand_no_totals, TagLookupRules(track_disc_format="number_only"), current_track=trk_with_totals
            )
            self.assertEqual(n_num["track_num"], "3")
            self.assertEqual(n_num["disc_num"], "1")

            cand_1disc = LookupCandidate(
                source="iTunes", title="Song 1", artists=["A"], track_num=1, track_total=8, disc_num=1, disc_total=1
            )
            self.assertEqual(
                normalize_candidate_for_riffle(cand_1disc, TagLookupRules(single_disc_mode="multi_only"))["disc_num"],
                "",
            )
            self.assertEqual(
                normalize_candidate_for_riffle(cand_1disc, TagLookupRules(single_disc_mode="always"))["disc_num"],
                "1/1",
            )

            # 1b. Diff-table copy/paste/edit & media transport preview callbacks
            played: list[str] = []
            dlg_edit = TagLookupDialog(
                [t0],
                settings=settings,
                auto_start=False,
                play_track_cb=lambda tr: played.append(tr.abs_path),
            )
            dlg_edit.apply_lookup_results(
                [
                    TrackLookupResult(
                        track=t0,
                        query="Time",
                        candidates=[
                            LookupCandidate(
                                source="Gemini (Google Search)",
                                score=95.0,
                                title="Time",
                                artists=["Pink Floyd"],
                                album="The Dark Side of the Moon",
                                original_date="1973-03-01",
                            )
                        ],
                    )
                ]
            )
            # Copy Current Value (row 0 = title -> "Time (Old)") and paste into Proposed
            dlg_edit.diff_table.setCurrentCell(0, 2)
            dlg_edit._copy_active_diff_cell()
            self.assertEqual(app.clipboard().text(), "Time (Old)")
            app.clipboard().setText("Time (Custom Edit)")
            dlg_edit._paste_into_active_diff_proposed()
            self.assertEqual(dlg_edit.diff_table.item(0, 3).text(), "Time (Custom Edit)")
            self.assertEqual(dlg_edit._proposed_values[0]["title"], "Time (Custom Edit)")
            self.assertTrue(dlg_edit._field_checked[0]["title"])
            # Copy Current -> Proposed resets Proposed back to Current and unchecks Apply
            dlg_edit._copy_current_to_proposed(0)
            self.assertEqual(dlg_edit.diff_table.item(0, 3).text(), "Time (Old)")
            self.assertFalse(dlg_edit._field_checked[0]["title"])
            # Field dropdown switches cleanly between single-field focus and All Fields
            date_idx = dlg_edit.focus_field_combo.findData("date")
            self.assertGreaterEqual(date_idx, 0)
            dlg_edit.focus_field_combo.setCurrentIndex(date_idx)
            self.assertEqual(dlg_edit._focus_field, "date")
            self.assertTrue(dlg_edit._field_checked[0]["date"])
            self.assertFalse(dlg_edit._field_checked[0]["album"])
            dlg_edit._clear_focus_field()
            self.assertIsNone(dlg_edit._focus_field)
            self.assertEqual(dlg_edit.focus_field_combo.currentData(), "")
            # Transport Space callback previews active track
            dlg_edit._toggle_or_preview_active_track()
            self.assertEqual(played, [t0.abs_path])
            dlg_edit.close()

            # Player bar volume adjustment clamping (Ctrl+Up / Ctrl+Down)
            from riffle.player import PreviewPlayerBar
            pb_test = PreviewPlayerBar(initial_volume=95)
            self.assertEqual(pb_test.adjust_volume(10), 100)
            self.assertEqual(pb_test.adjust_volume(-15), 85)
            self.assertEqual(pb_test.adjust_volume(-200), 0)
            pb_test.stop_and_hide()

            # 2. Full atomic write of tags + per-file cover art via MainWindow + single-step Compound Ctrl+Z / Ctrl+Y
            img = QImage(32, 32, QImage.Format.Format_RGB32)
            img.fill(Qt.GlobalColor.darkBlue)
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "JPEG")
            art_payload = prepare_artwork_payload_from_bytes(bytes(buf.data()), source_name="test.jpg")

            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.model.set_tracks([t0])

            win._start_metadata_write(
                tracks=[t0],
                label="Online Auto-Tagger",
                per_file_tag_changes={
                    t0.abs_path: {
                        "title": "Time",
                        "date": "1973-03-01",
                        "composer": "Roger Waters",
                    }
                },
                per_file_artwork={t0.abs_path: art_payload},
            )
            self.assertIsNotNone(win.meta_worker)
            win.meta_worker.wait(5000)
            app.processEvents()

            reloaded = read_track_metadata(wav_path, root)
            self.assertEqual(reloaded.title, "Time")
            self.assertEqual(reloaded.raw_date, "1973-03-01")
            self.assertEqual(reloaded.composer, "Roger Waters")
            self.assertIsNotNone(extract_track_artwork(wav_path))

            # Undo (Ctrl+Z) restores BOTH original tags (including date="2011") AND removes cover art!
            win.undo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()

            after_undo = read_track_metadata(wav_path, root)
            self.assertEqual(after_undo.title, "Time (Old)")
            self.assertEqual(after_undo.raw_date, "2011")
            self.assertEqual(after_undo.composer, "")
            self.assertIsNone(extract_track_artwork(wav_path))

            # Redo (Ctrl+Y) reapplies BOTH tags AND cover art!
            win.redo_last_action()
            if win._undo_meta_worker is not None:
                win._undo_meta_worker.wait(5000)
            app.processEvents()

            after_redo = read_track_metadata(wav_path, root)
            self.assertEqual(after_redo.title, "Time")
            self.assertEqual(after_redo.raw_date, "1973-03-01")
            self.assertEqual(after_redo.composer, "Roger Waters")
            self.assertIsNotNone(extract_track_artwork(wav_path))

            # 3. Audit filters: "Missing Album Artist" & "Missing Any Core Tag" include album_artist
            t_full = _make_track(
                abs_path="/tmp/core_full.flac",
                title="Full",
                artist="A",
                album_artist="A",
                album="Alb",
                genre="Rock",
                language="English",
                year=2020,
                raw_date="2020",
            )
            t_no_aa = _make_track(
                abs_path="/tmp/core_no_aa.flac",
                title="No AA",
                artist="A",
                album_artist="",
                album="Alb",
                genre="Rock",
                language="English",
                year=2020,
                raw_date="2020",
            )
            win.model.set_tracks([t_full, t_no_aa])
            win.audit_combo.setCurrentText("Missing Album Artist")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path, t_no_aa.abs_path)

            win.audit_combo.setCurrentText("Missing Any Core Tag")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path, t_no_aa.abs_path)
            win.close()

    def test_isolate_column_shortcut_and_clear_isolation(self):
        """Ctrl+I isolates by active column/value non-destructively; Ctrl+Shift+I clears isolation keeping search."""
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "iso.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            t1 = _make_track(
                abs_path="/tmp/album1/01.flac",
                title="Song One",
                artist="A. R. Rahman; Mohit Chauhan",
                album_artist="A. R. Rahman",
                album="Rockstar",
                year=2011,
                raw_date="2011",
            )
            t2 = _make_track(
                abs_path="/tmp/album1/02.flac",
                title="Song Two",
                artist="Mohit Chauhan",
                album_artist="A. R. Rahman",
                album="Rockstar",
                year=2011,
                raw_date="2011",
            )
            t3 = _make_track(
                abs_path="/tmp/album2/03.flac",
                title="Song Three",
                artist="Pink Floyd",
                album_artist="",
                album="Dark Side",
                year=1973,
                raw_date="1973",
            )
            win.model.set_tracks([t1, t2, t3])

            # 1. Isolate by Album Artist (col 14) on t1 -> matches t1 & t2
            idx_aa = win.proxy.mapFromSource(win.model.index(0, 14))
            self.assertTrue(win.isolate_by_index(idx_aa))
            self.assertEqual(win.proxy.rowCount(), 2)
            self.assertFalse(win.isolate_banner.isHidden())

            # 2. Clear isolation (Ctrl+Shift+I) restores all 3 songs while keeping search text intact
            win.search_edit.setText("Song")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 2)
            self.assertTrue(win.clear_isolation())
            self.assertEqual(win.search_edit.text(), "Song")
            self.assertEqual(win.proxy.rowCount(), 3)
            self.assertTrue(win.isolate_banner.isHidden())

            # 3. Isolate empty Album Artist on t3 -> matches only t3
            win.clear_filters()
            idx_empty_aa = win.proxy.mapFromSource(win.model.index(2, 14))
            self.assertTrue(win.isolate_by_index(idx_empty_aa))
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path, t3.abs_path)

            # 4. clear_filters() also clears isolation
            win.clear_filters()
            self.assertEqual(win.proxy.rowCount(), 3)
            self.assertTrue(win.isolate_banner.isHidden())
            win.close()

    def test_progress_dialog_fixed_width_and_elided_labels(self):
        from riffle.app import MainWindow, _ElidedProgressDialog
        from riffle.player import ElidedLabel

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "prog_width.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            prog = win._make_progress_dialog("Saving Tags", "Starting...", 10)
            self.assertIsInstance(prog, _ElidedProgressDialog)
            prog.show()
            app.processEvents()
            self.assertEqual(prog.width(), 440)

            long_name = "01 - " + ("Very Long Symphonic Movement Title " * 8) + ".flac"
            prog.setLabelText(f"Saving Tags (1/10): {long_name}")
            app.processEvents()
            self.assertEqual(prog.width(), 440)
            self.assertEqual(prog.labelText(), f"Saving Tags (1/10): {long_name}")
            self.assertIsInstance(prog._elided_label, ElidedLabel)
            self.assertNotEqual(prog._elided_label.text(), prog.labelText())

            prog.setLabelText("Saving Tags (2/10): short.mp3")
            app.processEvents()
            self.assertEqual(prog.width(), 440)
            self.assertEqual(prog._elided_label.text(), "Saving Tags (2/10): short.mp3")

            prog.close()
            win.close()

    def test_path_sync_tier1_and_tier2_deterministic(self):
        from dataclasses import replace
        from riffle.organizer import (
            DEFAULT_PATTERNS,
            check_edited_track_path_sync,
            is_track_path_out_of_sync,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Library"
            outside = Path(tmp).resolve() / "Downloads"
            p_synced = root / "Pink Floyd" / "Dark Side" / "04 - Time - Pink Floyd.flac"
            p_custom = root / "Rock" / "English" / "Pink Floyd" / "04 - Time.flac"
            p_nonstd = root / "Mixtapes" / "loose_track.flac"
            p_outside = outside / "Pink Floyd" / "Dark Side" / "04 - Time - Pink Floyd.flac"

            def _mk(p: Path, **kw) -> Track:
                base = dict(
                    abs_path=str(p),
                    rel_path=p.name,
                    title="Time",
                    artist="Pink Floyd",
                    album_artist="Pink Floyd",
                    album="Dark Side",
                    composer="",
                    genre="Rock",
                    language="English",
                    comment="",
                    year=1973,
                    raw_date="1973",
                    track_num=4,
                    disc_num=None,
                    fmt="FLAC",
                    is_lossless=True,
                    is_hires=False,
                    sample_rate=44100,
                    bit_depth=16,
                    bitrate=1000,
                    duration=413.0,
                    size=1024,
                )
                base.update(kw)
                return Track(**base)

            # Tier 1: saved pattern using %genre% and %language%
            pat_custom = "%genre%/%language%/%albumartist%/$num(%track%,2) - %title%"
            old_c = _mk(p_custom)
            self.assertFalse(is_track_path_out_of_sync(old_c, str(root), pat_custom))
            # Editing Genre (used in pattern) -> flagged
            new_c = replace(old_c, genre="Prog Rock")
            out, det = check_edited_track_path_sync(
                old_c, new_c, organize_pattern=pat_custom, organize_base_dir=str(root), library_root=str(root)
            )
            self.assertTrue(out)
            self.assertIsNone(det)
            # Editing Comment (not in pattern) -> silent
            new_c_comment = replace(old_c, comment="Remaster")
            out, _ = check_edited_track_path_sync(
                old_c, new_c_comment, organize_pattern=pat_custom, organize_base_dir=str(root), library_root=str(root)
            )
            self.assertFalse(out)

            # Tier 1 Catch #1: pre-existing non-standard path + unrelated edit -> stays silent
            old_ns = _mk(p_nonstd)
            new_ns_comment = replace(old_ns, comment="Note")
            out, _ = check_edited_track_path_sync(
                old_ns, new_ns_comment, organize_pattern=pat_custom, organize_base_dir=str(root), library_root=str(root)
            )
            self.assertFalse(out)
            # Path-affecting edit on non-standard path -> flagged
            new_ns_title = replace(old_ns, title="Time (Edit)")
            out, _ = check_edited_track_path_sync(
                old_ns, new_ns_title, organize_pattern=pat_custom, organize_base_dir=str(root), library_root=str(root)
            )
            self.assertTrue(out)

            # Tier 1: file outside both organize_base_dir and library_root -> ignored
            old_out = _mk(p_outside)
            new_out = replace(old_out, title="Changed")
            out, _ = check_edited_track_path_sync(
                old_out, new_out, organize_pattern=DEFAULT_PATTERNS[0], organize_base_dir=str(root), library_root=str(root)
            )
            self.assertFalse(out)

            # Tier 1: stale/unrelated organize_base_dir falls back to currently scanned library_root
            from riffle.organizer import resolve_effective_organize_base
            stale_tmp = Path(tmp) / "TemporaryLib"
            stale_tmp.mkdir(parents=True, exist_ok=True)
            self.assertEqual(
                resolve_effective_organize_base(str(stale_tmp), str(root)),
                str(root.resolve()),
            )
            # Subfolder of organize_base_dir keeps parent organize_base_dir (avoids double nesting)
            sub_dir = root / "Pink Floyd"
            self.assertEqual(
                resolve_effective_organize_base(str(root), str(sub_dir)),
                str(root.resolve()),
            )
            # Editing a track in scanned library_root IS detected even when organize_base_dir is stale
            old_stale = _mk(p_synced)
            new_stale = replace(old_stale, album="Dark Side (Renamed)")
            out, _ = check_edited_track_path_sync(
                old_stale,
                new_stale,
                organize_pattern=DEFAULT_PATTERNS[0],
                organize_base_dir=str(stale_tmp),
                library_root=str(root),
            )
            self.assertTrue(out)

            # Tier 2: empty organize_pattern detects exact DEFAULT_PATTERNS match on old_track
            old_s = _mk(p_synced)
            new_s = replace(old_s, title="Time (2011 Remaster)")
            out, det = check_edited_track_path_sync(
                old_s, new_s, organize_pattern="", organize_base_dir="", library_root=str(root)
            )
            self.assertTrue(out)
            self.assertEqual(det, DEFAULT_PATTERNS[0])

            # Tier 2: non-matching custom layout stays silent (deterministic, no guessing)
            out, det = check_edited_track_path_sync(
                old_ns, new_ns_title, organize_pattern="", organize_base_dir="", library_root=str(root)
            )
            self.assertFalse(out)
            self.assertIsNone(det)

            # Case-only tag edit must be detected even on case-insensitive filesystems (Windows NTFS)
            from riffle.organizer import build_organize_plan, safe_move_file
            case_src = root / "Pink Floyd" / "Dark Side" / "04 - time - Pink Floyd.flac"
            case_src.parent.mkdir(parents=True, exist_ok=True)
            case_src.write_bytes(b"case-test")
            t_case_old = _mk(case_src, title="time")
            t_case_new = replace(t_case_old, title="Time")
            self.assertTrue(is_track_path_out_of_sync(t_case_new, str(root), DEFAULT_PATTERNS[0]))
            plan_case = build_organize_plan([t_case_new], base_dir=root, pattern=DEFAULT_PATTERNS[0])
            self.assertEqual(plan_case.items[0].status, "rename")
            assert plan_case.items[0].dst is not None
            safe_move_file(case_src, plan_case.items[0].dst)
            self.assertIn("04 - Time - Pink Floyd.flac", os.listdir(case_src.parent))

    def test_path_sync_audit_filter_and_badge(self):
        from dataclasses import replace
        from riffle.app import MainWindow
        from riffle.organizer import DEFAULT_PATTERNS

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Music"
            p1 = root / "Artist A" / "Album A" / "01 - Song A - Artist A.flac"
            p2 = root / "Artist B" / "Wrong Folder" / "02 - Song B - Artist B.flac"
            t1 = Track(
                abs_path=str(p1),
                rel_path="Artist A/Album A/01 - Song A - Artist A.flac",
                title="Song A",
                artist="Artist A",
                album_artist="Artist A",
                album="Album A",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=2020,
                raw_date="2020",
                track_num=1,
                disc_num=None,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=900,
                duration=180.0,
                size=1024,
            )
            t2 = Track(
                abs_path=str(p2),
                rel_path="Artist B/Wrong Folder/02 - Song B - Artist B.flac",
                title="Song B",
                artist="Artist B",
                album_artist="Artist B",
                album="Album B",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=2021,
                raw_date="2021",
                track_num=2,
                disc_num=None,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=900,
                duration=200.0,
                size=1024,
            )
            settings = QSettings(str(Path(tmp) / "sync_badge.ini"), QSettings.Format.IniFormat)
            settings.setValue("organize_pattern", DEFAULT_PATTERNS[0])
            settings.setValue("organize_base_dir", str(root))
            win = MainWindow(settings=settings)
            win.library_root = str(root)
            win.model.set_tracks([t1, t2])
            win.apply_filters()

            # Default filter should NOT count organize context as an active filter
            self.assertFalse(win.proxy.has_active_filters())
            self.assertEqual(win.proxy.rowCount(), 2)

            # Audit filter: Path Out of Sync (Tag → File) matches only t2
            win.audit_combo.setCurrentText("Path Out of Sync (Tag → File)")
            win.apply_filters()
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(
                win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path, t2.abs_path
            )

            # Live badge: editing t1's title flags it as Tag → File (1)
            t1_edited = replace(t1, title="Song A (Edited)")
            win.model.apply_updated_tracks([(t1.abs_path, t1_edited)])
            win._update_path_sync_after_tag_edits({t1.abs_path: t1}, [(t1.abs_path, t1_edited)])
            self.assertEqual(win.tag_to_file_btn.text(), "Tag → File (1)")
            self.assertTrue(win.ttf_sync_out_of_sync_act.isVisible())

            # Unrelated edit (comment) on already-pending t1 keeps it pending
            t1_comment = replace(t1_edited, comment="Hi")
            win.model.apply_updated_tracks([(t1.abs_path, t1_comment)])
            win._update_path_sync_after_tag_edits(
                {t1.abs_path: t1_edited}, [(t1.abs_path, t1_comment)]
            )
            self.assertEqual(win.tag_to_file_btn.text(), "Tag → File (1)")

            # Reverting title back to original clears badge automatically
            t1_reverted = replace(t1_comment, title="Song A")
            win.model.apply_updated_tracks([(t1.abs_path, t1_reverted)])
            win._update_path_sync_after_tag_edits(
                {t1.abs_path: t1_comment}, [(t1.abs_path, t1_reverted)]
            )
            self.assertEqual(win.tag_to_file_btn.text(), "Tag → File")
            self.assertFalse(win.ttf_sync_out_of_sync_act.isVisible())

            # Flag again and verify dismiss clears it so close() won't prompt
            win.model.apply_updated_tracks([(t1.abs_path, t1_edited)])
            win._update_path_sync_after_tag_edits(
                {t1.abs_path: t1_reverted}, [(t1.abs_path, t1_edited)]
            )
            self.assertEqual(win.tag_to_file_btn.text(), "Tag → File (1)")
            win.dismiss_path_sync_reminder()
            self.assertEqual(win.tag_to_file_btn.text(), "Tag → File")
            win.close()

    def test_tag_to_file_relative_diff_highlight_and_strip(self):
        from riffle.organizer import build_path_diff_html, format_display_path
        from riffle.ui.dialogs.tags import TagToFileDialog, _DIFF_HTML_ROLE

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Library"
            src_file = root / "Pink Floyd" / "Dark Side" / "04 - Time - Pink Floyd.flac"
            src_file.parent.mkdir(parents=True, exist_ok=True)
            src_file.write_bytes(b"fake")

            # Relative display strips base_dir prefix
            self.assertEqual(
                format_display_path(src_file, str(root)),
                str(Path("Pink Floyd") / "Dark Side" / "04 - Time - Pink Floyd.flac"),
            )
            # Word-level diff highlights whole changed words and preserves unchanged .flac extension
            b_html, a_html = build_path_diff_html(
                "A & B/Old <Album>/04 - Remaster.flac",
                "A & B/New <Album>/05 - Remastered.flac",
            )
            self.assertIn("A &amp; B/", b_html)
            self.assertIn(">Old</span>", b_html)
            self.assertIn(">New</span>", a_html)
            self.assertIn(">Remaster</span>", b_html)
            self.assertIn(">Remastered</span>", a_html)
            self.assertTrue(b_html.endswith(".flac"))
            self.assertTrue(a_html.endswith(".flac"))

            # Anti-confetti: mostly-different aligned folder highlights whole folder segment
            b_anti, a_anti = build_path_diff_html(
                "Pink Floyd/Dark Side/04 - Time.flac",
                "Pink Floyd/Division Bell/04 - Time.flac",
            )
            self.assertIn(">Dark Side</span>", b_anti)
            self.assertIn(">Division Bell</span>", a_anti)

            trk = Track(
                abs_path=str(src_file),
                rel_path="Pink Floyd/Dark Side/04 - Time - Pink Floyd.flac",
                title="Time (2011 Remaster)",
                artist="Pink Floyd",
                album_artist="Pink Floyd",
                album="Dark Side",
                composer="",
                genre="Rock",
                language="English",
                comment="",
                year=1973,
                raw_date="1973",
                track_num=4,
                disc_num=None,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=1000,
                duration=413.0,
                size=4,
            )
            settings = QSettings(str(Path(tmp) / "diff_dlg.ini"), QSettings.Format.IniFormat)
            settings.setValue("organize_base_dir", str(root))
            settings.setValue("organize_pattern", "%albumartist%/%album%/$num(%track%,2) - %title% - %artist%")

            dlg = TagToFileDialog(tracks=[trk], settings=settings, library_root=str(root))
            dlg.show()
            app.processEvents()

            # Preview table shows relative paths (not starting with tmp root), smooth scroll & diff strip
            from PyQt6.QtWidgets import QAbstractItemView
            self.assertEqual(
                dlg.preview_table.horizontalScrollMode(),
                QAbstractItemView.ScrollMode.ScrollPerPixel,
            )
            self.assertFalse(dlg.show_full_paths_chk.isChecked())
            cur_item = dlg.preview_table.item(0, 2)
            new_item = dlg.preview_table.item(0, 3)
            self.assertFalse(cur_item.text().startswith(str(root)))
            self.assertIn("#16a34a", new_item.data(_DIFF_HTML_ROLE))
            self.assertTrue(dlg.diff_box.isVisible())
            self.assertIn("2011 Remaster", dlg.diff_after_lbl.text())
            self.assertIn("#16a34a", dlg.diff_after_lbl.text())

            # Toggling Show full paths switches table + diff strip to full paths and persists
            dlg.show_full_paths_chk.setChecked(True)
            app.processEvents()
            self.assertTrue(dlg.preview_table.item(0, 2).text().startswith(str(root)))
            self.assertTrue(settings.value("organize_show_full_paths", False, type=bool))
            dlg.close()

    def test_tag_lookup_apply_current_button(self):
        from riffle.tag_lookup import LookupCandidate, TrackLookupResult
        from riffle.ui.dialogs.tag_lookup import TagLookupDialog

        app = QApplication.instance() or QApplication([])
        t1 = Track(
            abs_path="/music/a.flac",
            rel_path="a.flac",
            title="Old A",
            artist="Artist A",
            album_artist="Artist A",
            album="Album A",
            composer="",
            genre="",
            language="",
            comment="",
            year=None,
            raw_date="",
            track_num=1,
            disc_num=1,
            fmt="FLAC",
            is_lossless=True,
            is_hires=False,
            sample_rate=44100,
            bit_depth=16,
            bitrate=900,
            duration=180.0,
            size=1000,
        )
        t2 = dataclasses.replace(t1, abs_path="/music/b.flac", rel_path="b.flac", title="Old B")

        # Hidden when only 1 song is open; no button steals Enter as autoDefault
        from PyQt6.QtWidgets import QDialog, QPushButton
        dlg_single = TagLookupDialog([t1], auto_start=False)
        self.assertTrue(dlg_single.apply_current_btn.isHidden())
        for btn in dlg_single.findChildren(QPushButton):
            self.assertFalse(btn.autoDefault())
            self.assertFalse(btn.isDefault())
        dlg_single.close()

        # Visible for multiple songs; applies only active row, stays on same row, keeps dialog open
        applied_calls: list[tuple[str, dict[str, str]]] = []

        def _fake_apply(trk: Track, changes: dict[str, str], _art):
            applied_calls.append((trk.abs_path, dict(changes)))
            updated = dataclasses.replace(
                trk,
                title=changes.get("title", trk.title),
                raw_date=changes.get("date", trk.raw_date),
                language=changes.get("language", trk.language),
            )
            return updated, None

        dlg = TagLookupDialog([t1, t2], auto_start=False, apply_single_cb=_fake_apply)
        self.assertFalse(dlg.apply_current_btn.isHidden())
        c1 = LookupCandidate(
            source="Gemini",
            title="New A",
            artists=["Artist A"],
            album_artist="Artist A",
            album="Album A",
            original_date="2024-05-01",
            languages=["English"],
            score=95.0,
        )
        c2 = LookupCandidate(
            source="Gemini",
            title="New B",
            artists=["Artist A"],
            album_artist="Artist A",
            album="Album A",
            original_date="2024-05-02",
            languages=["English"],
            score=95.0,
        )
        dlg.apply_lookup_results([
            TrackLookupResult(track=t1, query="a", candidates=[c1]),
            TrackLookupResult(track=t2, query="b", candidates=[c2]),
        ])
        self.assertEqual(dlg._active_row, 0)
        self.assertTrue(dlg.apply_current_btn.isEnabled())

        dlg._on_apply_current()
        self.assertEqual(len(applied_calls), 1)
        self.assertEqual(applied_calls[0][0], "/music/a.flac")
        self.assertEqual(applied_calls[0][1]["title"], "New A")
        # Stays on same row (0), Current Value updated, top & diff checkboxes unchecked, button disabled
        self.assertEqual(dlg._active_row, 0)
        self.assertEqual(dlg.diff_table.item(0, 2).text(), "New A")
        self.assertEqual(dlg.tracks_table.item(0, 3).text(), "✓ Applied")
        self.assertFalse(dlg._track_enabled[0])
        self.assertFalse(dlg._track_check_boxes[0].isChecked())
        self.assertFalse(dlg._diff_check_boxes["title"].isChecked())
        self.assertTrue(dlg._track_enabled[1])
        self.assertTrue(dlg._track_check_boxes[1].isChecked())
        self.assertFalse(dlg.apply_current_btn.isEnabled())
        # Row 1 still pending and Apply Checked still enabled
        self.assertTrue(dlg.apply_btn.isEnabled())
        pending_tags, _ = dlg._compute_pending_changes()
        self.assertNotIn("/music/a.flac", pending_tags)
        self.assertIn("/music/b.flac", pending_tags)

        # Switching to row 1 re-enables Apply Current
        dlg.tracks_table.selectRow(1)
        dlg.tracks_table.setCurrentCell(1, 1)
        app.processEvents()
        self.assertEqual(dlg._active_row, 1)
        self.assertTrue(dlg.apply_current_btn.isEnabled())

        # Upper-list bulk checkbox actions (context menu helpers)
        dlg._bulk_set_tracks_checked("all")
        self.assertEqual(dlg._track_enabled, [True, True])
        dlg._bulk_set_tracks_checked("none")
        self.assertEqual(dlg._track_enabled, [False, False])
        dlg._bulk_set_tracks_checked("pending")
        self.assertEqual(dlg._track_enabled, [False, True])
        dlg._bulk_set_tracks_checked("invert")
        self.assertEqual(dlg._track_enabled, [True, False])
        dlg._bulk_set_tracks_checked("unapplied")
        self.assertEqual(dlg._track_enabled, [False, True])
        dlg._bulk_set_tracks_checked("unscanned")
        self.assertEqual(dlg._track_enabled, [False, False])
        dlg._results[1] = TrackLookupResult(track=t2, query="")
        dlg._bulk_set_tracks_checked("unscanned")
        self.assertEqual(dlg._track_enabled, [False, True])
        dlg._bulk_set_tracks_checked("unapplied")
        self.assertEqual(dlg._track_enabled, [False, False])
        dlg._results[1] = TrackLookupResult(track=t2, query="b", candidates=[c2])

        # Click-to-zoom cover preview reuses ArtworkZoomDialog for both current & online artwork
        from unittest.mock import patch
        from PyQt6.QtGui import QImage
        from PyQt6.QtCore import QBuffer, QIODevice
        from riffle.tag_editor import ArtworkPayload

        img = QImage(32, 32, QImage.Format.Format_RGB32)
        img.fill(0xFF336699)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        png_bytes = bytes(buf.data())
        art = ArtworkPayload(data=png_bytes, mime="image/png", width=32, height=32)
        dlg._current_cover_cache[t2.abs_path] = art
        dlg._cover_payloads[1] = art
        dlg._render_cover_strip(1)
        self.assertEqual(dlg.cur_art_thumb.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.assertEqual(dlg.new_art_thumb.cursor().shape(), Qt.CursorShape.PointingHandCursor)

        zoomed: list[str] = []

        class _FakeZoom:
            def __init__(self, payload, title, parent=None):
                zoomed.append(title)
            def exec(self):
                return 1

        with patch("riffle.ui.dialogs.tag_lookup.ArtworkZoomDialog", _FakeZoom):
            dlg._zoom_current_cover()
            dlg._zoom_online_cover()
        self.assertEqual(len(zoomed), 2)
        self.assertIn("(Current)", zoomed[0])
        self.assertIn("(Online)", zoomed[1])
        dlg.close()

        # Smart Apply Checked: stays open when unchecked songs remain, auto-closes when all are applied
        batch_calls: list[list[str]] = []

        def _fake_batch(tracks, tag_map, art_map):
            batch_calls.append([t.abs_path for t in tracks])
            out = {}
            for t in tracks:
                ch = tag_map.get(t.abs_path, {})
                out[t.abs_path] = dataclasses.replace(t, title=ch.get("title", t.title))
            return out, []

        dlg_smart = TagLookupDialog([t1, t2], auto_start=False, apply_batch_cb=_fake_batch)
        dlg_smart.apply_lookup_results([
            TrackLookupResult(track=t1, query="a", candidates=[c1]),
            TrackLookupResult(track=t2, query="b", candidates=[c2]),
        ])
        # Uncheck row 1, apply only row 0 -> stays open (not Accepted)
        dlg_smart._set_track_enabled_ui(1, False)
        dlg_smart._update_summary()
        dlg_smart._on_apply()
        self.assertEqual(batch_calls, [["/music/a.flac"]])
        self.assertEqual(dlg_smart.result(), 0)  # still open (not Accepted)
        self.assertFalse(dlg_smart._track_enabled[0])
        self.assertEqual(dlg_smart.tracks_table.item(0, 3).text(), "✓ Applied")
        # Now check row 1 and apply -> no remaining unapplied songs, so auto-closes (Accepted)
        dlg_smart._set_track_enabled_ui(1, True)
        dlg_smart._update_summary()
        dlg_smart._on_apply()
        self.assertEqual(dlg_smart.result(), int(QDialog.DialogCode.Accepted))
        self.assertEqual(dlg_smart.per_file_tag_changes().get("/music/b.flac", {}).get("title"), "New B")
        dlg_smart.close()

    def test_tag_lookup_deep_search_source_mode(self):
        from unittest.mock import patch
        from riffle.tag_lookup import (
            SOURCE_MODES,
            TagLookupRules,
            TagLookupWorker,
            TrackLookupResult,
        )
        from riffle.ui.dialogs.tag_lookup import TagLookupDialog

        app = QApplication.instance() or QApplication([])
        self.assertIn(("deep", "Deep Search"), SOURCE_MODES)
        self.assertIn(("deep_gemini", "Deep Search (Gemini Only)"), SOURCE_MODES)

        t1 = Track(
            abs_path="/music/a.flac",
            rel_path="a.flac",
            title="Song A",
            artist="Artist A",
            album_artist="Artist A",
            album="Album A",
            composer="",
            genre="",
            language="",
            comment="",
            year=None,
            raw_date="",
            track_num=1,
            disc_num=1,
            fmt="FLAC",
            is_lossless=True,
            is_hires=False,
            sample_rate=44100,
            bit_depth=16,
            bitrate=900,
            duration=180.0,
            size=1000,
        )
        t2 = dataclasses.replace(t1, abs_path="/music/b.flac", rel_path="b.flac", title="Song B")

        dlg = TagLookupDialog([t1, t2], auto_start=False)
        keys = [dlg.source_combo.itemData(i) for i in range(dlg.source_combo.count())]
        self.assertIn("deep", keys)
        self.assertIn("deep_gemini", keys)
        # Mode auto-disables to Track-by-Track when a Deep Search source is selected and restores on switch back
        dlg.source_combo.setCurrentIndex(keys.index("hybrid"))
        self.assertTrue(dlg.mode_combo.isEnabled())
        dlg.mode_combo.setCurrentIndex(1)  # Match as Album
        dlg.source_combo.setCurrentIndex(keys.index("deep"))
        self.assertFalse(dlg.mode_combo.isEnabled())
        self.assertEqual(dlg.mode_combo.currentIndex(), 0)
        dlg.source_combo.setCurrentIndex(keys.index("deep_gemini"))
        self.assertFalse(dlg.mode_combo.isEnabled())
        self.assertEqual(dlg.mode_combo.currentIndex(), 0)
        dlg.source_combo.setCurrentIndex(keys.index("hybrid"))
        self.assertTrue(dlg.mode_combo.isEnabled())
        self.assertEqual(dlg.mode_combo.currentIndex(), 1)
        dlg.close()

        # TagLookupWorker with source="deep" / "deep_gemini" runs 1-by-1 lookup_single_track with force_deep=True
        for mode_key in ("deep", "deep_gemini"):
            calls: list[tuple[str, str, bool]] = []

            def _fake_single(trk, source, rules, query_override="", force_deep=False, cancel_check=None):
                calls.append((trk.abs_path, source, force_deep))
                return TrackLookupResult(track=trk, query=trk.title, candidates=[])

            worker = TagLookupWorker(
                [t1, t2],
                source=mode_key,
                rules=TagLookupRules(gemini_api_key="test-key"),
                mode="album",
                force_deep=False,
            )
            with patch("riffle.tag_lookup.lookup_single_track", side_effect=_fake_single):
                worker.run()

            self.assertEqual(
                calls,
                [("/music/a.flac", mode_key, True), ("/music/b.flac", mode_key, True)],
            )

    def test_audio_quality_spectral_bitdepth_integrity_and_spectrogram(self):
        import shutil
        import subprocess
        from riffle.quality import (
            analyze_track_quality,
            export_quality_report_csv,
            export_quality_report_html,
            render_spectrogram_png,
        )
        from riffle.scanner import read_track_metadata

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def _gen(args: list[str], out_path: Path):
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-y", "-v", "error", *args, str(out_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )

            # 1. Genuine 44.1 kHz / 16-bit full-band lossless FLAC
            genuine_p = root / "genuine.flac"
            _gen(
                ["-f", "lavfi", "-i", "anoisesrc=color=white:r=44100:d=4:a=0.25", "-ac", "2", "-sample_fmt", "s16"],
                genuine_p,
            )
            tr_gen = read_track_metadata(genuine_p, root)
            res_gen = analyze_track_quality(tr_gen, scan_mode="full")
            self.assertEqual(res_gen.verdict, "Genuine Lossless")
            self.assertGreater(res_gen.cutoff_hz, 20500.0)
            self.assertEqual(res_gen.integrity_status, "OK")
            self.assertIsNotNone(res_gen.lufs_integrated)
            self.assertIsNotNone(res_gen.dr_score)
            self.assertGreater(len(res_gen.psd_freqs_hz), 40)

            # 2. Fake lossless / Transcode (real 128 kbps MP3 transcoded into 44.1 kHz FLAC)
            mp3_128 = root / "tmp128.mp3"
            fake_tr_p = root / "transcode.flac"
            _gen(["-i", str(genuine_p), "-c:a", "libmp3lame", "-b:a", "128k"], mp3_128)
            _gen(["-i", str(mp3_128), "-sample_fmt", "s16"], fake_tr_p)
            tr_fake = read_track_metadata(fake_tr_p, root)
            res_fake = analyze_track_quality(tr_fake, scan_mode="fast")
            self.assertEqual(res_fake.verdict, "Likely Transcode")
            self.assertIn("transcode", res_fake.flags)
            self.assertLess(res_fake.cutoff_hz, 17500.0)

            # 3. Fake 24-bit (16-bit PCM zero-padded into 24-bit WAV)
            src16 = root / "src16.wav"
            fake24 = root / "fake24.wav"
            _gen(
                ["-f", "lavfi", "-i", "anoisesrc=color=white:r=44100:d=3:a=0.25", "-ac", "2", "-c:a", "pcm_s16le"],
                src16,
            )
            _gen(["-i", str(src16), "-c:a", "pcm_s24le"], fake24)
            tr_f24 = read_track_metadata(fake24, root)
            res_f24 = analyze_track_quality(tr_f24, scan_mode="fast")
            self.assertEqual(res_f24.effective_bit_depth, 16)
            self.assertIn("fake_24bit", res_f24.flags)
            self.assertEqual(res_f24.verdict, "Fake 24-bit")

            # 4. Fake Hi-Res (44.1 kHz upsampled to 96 kHz / 24-bit FLAC with 22 kHz wall)
            fake_hr = root / "fake_hires.flac"
            _gen(
                ["-i", str(src16), "-ar", "96000", "-sample_fmt", "s32"],
                fake_hr,
            )
            tr_hr = read_track_metadata(fake_hr, root)
            res_hr = analyze_track_quality(tr_hr, scan_mode="fast")
            self.assertIn("fake_hires", res_hr.flags)
            self.assertEqual(res_hr.verdict, "Fake Hi-Res")

            # 5. Corrupt FLAC
            corrupt_p = root / "corrupt.flac"
            corrupt_p.write_bytes(b"fLaC" + b"\x00\xff\x12\x34" * 200)
            tr_bad = Track(
                abs_path=str(corrupt_p),
                rel_path="corrupt.flac",
                title="Corrupt",
                artist="Test",
                album_artist="",
                album="",
                composer="",
                genre="",
                language="",
                comment="",
                year=None,
                raw_date="",
                track_num=None,
                disc_num=None,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=0,
                sample_rate=44100,
                bit_depth=16,
                duration=3,
                size=corrupt_p.stat().st_size,
            )
            res_bad = analyze_track_quality(tr_bad, scan_mode="full")
            self.assertEqual(res_bad.verdict, "Corrupt")
            self.assertEqual(res_bad.integrity_status, "Corrupt")

            # 6. Spectrogram PNG generation
            png, nyq = render_spectrogram_png(str(genuine_p), width=400, height=200, sample_rate=44100)
            self.assertTrue(png.startswith(b"\x89PNG"))
            self.assertAlmostEqual(nyq, 22050.0, delta=10.0)

            # 7. CSV & HTML Report Export
            csv_p = root / "report.csv"
            html_p = root / "report.html"
            export_quality_report_csv([res_gen, res_fake, res_bad], str(csv_p))
            export_quality_report_html([res_gen, res_fake, res_bad], str(html_p))
            self.assertIn("Likely Transcode", csv_p.read_text(encoding="utf-8-sig"))
            self.assertIn("Riffle Audio Quality Report", html_p.read_text(encoding="utf-8"))

    def test_audio_quality_dialog_ui_filters_and_path_isolation(self):
        from riffle.quality import AudioQualityResult
        from riffle.ui.dialogs.quality import AudioQualityDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = QSettings(str(root / "qual.ini"), QSettings.Format.IniFormat)

            t1 = Track(
                abs_path=str(root / "good.flac"),
                rel_path="good.flac",
                title="Good Track",
                artist="Artist A",
                album_artist="Artist A",
                album="Alb",
                composer="",
                genre="",
                language="",
                comment="",
                year=2024,
                raw_date="2024",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=180,
                size=10_000_000,
            )
            t2 = Track(
                abs_path=str(root / "bad.flac"),
                rel_path="bad.flac",
                title="Fake Track",
                artist="Artist B",
                album_artist="Artist B",
                album="Alb",
                composer="",
                genre="",
                language="",
                comment="",
                year=2024,
                raw_date="2024",
                track_num=2,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                bitrate=900,
                sample_rate=44100,
                bit_depth=16,
                duration=180,
                size=10_000_000,
            )

            dlg = AudioQualityDialog(
                selected_tracks=[t1, t2],
                filtered_tracks=[t1, t2],
                all_tracks=[t1, t2],
                settings=settings,
                auto_start=False,
            )
            r1 = AudioQualityResult(
                abs_path=t1.abs_path,
                title=t1.title,
                artist=t1.artist,
                album=t1.album,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                is_dsd=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=900,
                duration=180,
                size=t1.size,
                verdict="Genuine Lossless",
                severity=0,
                quality_score=100,
                cutoff_hz=21800.0,
                integrity_status="OK",
            )
            r2 = AudioQualityResult(
                abs_path=t2.abs_path,
                title=t2.title,
                artist=t2.artist,
                album=t2.album,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                is_dsd=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=900,
                duration=180,
                size=t2.size,
                verdict="Likely Transcode",
                severity=4,
                quality_score=55,
                cutoff_hz=16000.0,
                shelf_drop_db=28.0,
                flags=["transcode"],
                integrity_status="OK",
            )
            dlg._on_result_ready(r1)
            dlg._on_result_ready(r2)
            self.assertEqual(dlg.table.rowCount(), 2)

            # Filter chips
            dlg._set_filter("fake")
            self.assertEqual(dlg.table.rowCount(), 1)
            dlg._set_filter("clean")
            self.assertEqual(dlg.table.rowCount(), 1)
            dlg._set_filter("all")
            self.assertEqual(dlg.table.rowCount(), 2)

            # Check Issues checks only r2
            dlg._check_all_problems()
            self.assertEqual(dlg._checked_paths, {t2.abs_path})
            dlg.close()

            # MainWindow path isolation from Audio Quality Check
            win = MainWindow(settings=settings)
            win.model.set_tracks([t1, t2])
            self.assertEqual(win.proxy.rowCount(), 2)
            win._on_quality_isolate([t2.abs_path])
            self.assertEqual(win.proxy.rowCount(), 1)
            self.assertEqual(win._track_from_proxy_index(win.proxy.index(0, 0)).abs_path, t2.abs_path)
            win.clear_isolation()
            self.assertEqual(win.proxy.rowCount(), 2)
            win.close()

    def test_audio_quality_forensic_mdct_pattern_md5_and_null_test(self):
        import shutil
        import subprocess
        from riffle.quality import (
            analyze_lossy_frame_pattern,
            analyze_track_quality,
            run_null_test,
        )
        from riffle.scanner import read_track_metadata

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def _gen(args: list[str], out_path: Path):
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-y", "-v", "error", *args, str(out_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                )

            gen = root / "gen.flac"
            mp3 = root / "t192.mp3"
            mp3f = root / "mp3_192.flac"
            aac = root / "t256.m4a"
            aacf = root / "aac_256.flac"

            expr = (
                "0.25*sin(2*PI*220*t)+0.15*sin(2*PI*660*t)+0.12*sin(2*PI*3500*t)"
                "+0.08*random(0)*pow(sin(2*PI*2.3*t),8)"
                "|0.25*sin(2*PI*277*t)+0.15*sin(2*PI*880*t)+0.12*sin(2*PI*4200*t)"
                "+0.08*random(1)*pow(sin(2*PI*2.3*t+0.4),8)"
            )
            _gen(["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d=14", "-sample_fmt", "s16"], gen)
            _gen(["-i", str(gen), "-c:a", "libmp3lame", "-b:a", "192k"], mp3)
            _gen(["-i", str(mp3), "-sample_fmt", "s16"], mp3f)
            _gen(["-i", str(gen), "-c:a", "aac", "-b:a", "256k"], aac)
            _gen(["-i", str(aac), "-sample_fmt", "s16"], aacf)

            # 1. Forensic MDCT frame-pattern detection
            c_gen, s_gen = analyze_lossy_frame_pattern(str(gen), 44100, 14)
            self.assertEqual(c_gen, "")
            self.assertLess(s_gen, 11.0)

            c_mp3, s_mp3 = analyze_lossy_frame_pattern(str(mp3f), 44100, 14)
            self.assertEqual(c_mp3, "MP3 (576-sample)")
            self.assertGreaterEqual(s_mp3, 15.0)

            c_aac, s_aac = analyze_lossy_frame_pattern(str(aacf), 44100, 14)
            self.assertEqual(c_aac, "AAC (1024-sample)")
            self.assertGreaterEqual(s_aac, 15.0)

            # 2. FLAC MD5 hex & total_samples populated in Full Audit
            res_gen = analyze_track_quality(read_track_metadata(gen, root), scan_mode="full")
            self.assertEqual(len(res_gen.flac_md5), 32)
            self.assertGreater(res_gen.total_samples, 500_000)

            # 3. Null Test: identical vs lossy residual
            nt_same = run_null_test(str(gen), str(gen), sr=44100)
            self.assertTrue(nt_same.bit_identical)
            self.assertEqual(nt_same.verdict, "Bit-Identical")
            self.assertEqual(nt_same.offset_samples, 0)

            nt_diff = run_null_test(str(gen), str(aacf), sr=44100)
            self.assertFalse(nt_diff.bit_identical)
            self.assertIn(nt_diff.verdict, ("Lossy / Subtle Difference", "Same Master (Level / EQ Shift)"))
            self.assertTrue(nt_diff.diff_spec_png.startswith(b"\x89PNG"))

            # 4. Abrupt truncation detection (11s loud sine with zero fade-out)
            trunc_p = root / "abrupt.flac"
            _gen(["-f", "lavfi", "-i", "sine=f=440:r=44100:d=11", "-af", "volume=4.0", "-ac", "2", "-sample_fmt", "s16"], trunc_p)
            res_tr = analyze_track_quality(read_track_metadata(trunc_p, root), scan_mode="full")
            self.assertTrue(res_tr.abrupt_ending)
            self.assertIn("abrupt_ending", res_tr.flags)

            # 5. Excessive trailing silence detection (2s tone + 11s silence)
            sil_p = root / "long_silence.flac"
            _gen(
                [
                    "-f", "lavfi", "-i", "sine=f=440:r=44100:d=2",
                    "-af", "apad=pad_dur=11",
                    "-ac", "2", "-sample_fmt", "s16",
                ],
                sil_p,
            )
            res_sil = analyze_track_quality(read_track_metadata(sil_p, root), scan_mode="full")
            self.assertGreaterEqual(res_sil.trailing_silence_sec, 10.0)
            self.assertIn("excessive_silence", res_sil.flags)

    def test_audio_quality_dialog_focuses_start_audit_for_enter(self):
        """AudioQualityDialog focuses Start Audit on open and Enter activates it only when focused."""
        from unittest.mock import patch
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QKeyEvent
        from riffle.ui.dialogs.quality import AudioQualityDialog

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "q_focus.ini"), QSettings.Format.IniFormat)
            dlg = AudioQualityDialog(
                selected_tracks=[],
                filtered_tracks=[],
                all_tracks=[],
                settings=settings,
                auto_start=False,
            )
            dlg.show()
            app.processEvents()
            app.processEvents()

            from PyQt6.QtWidgets import QStyle, QStyleOptionButton
            opt = QStyleOptionButton()
            dlg.start_btn.initStyleOption(opt)
            self.assertIs(dlg.focusWidget(), dlg.start_btn)
            self.assertTrue(bool(opt.state & QStyle.StateFlag.State_HasFocus))
            self.assertTrue(bool(opt.state & QStyle.StateFlag.State_KeyboardFocusChange))
            self.assertFalse(dlg.start_btn.autoDefault())
            self.assertFalse(dlg.start_btn.isDefault())

            clicks: list[int] = []
            dlg.start_btn.clicked.disconnect()
            dlg.start_btn.clicked.connect(lambda: clicks.append(1))

            with patch.object(dlg.start_btn, "hasFocus", return_value=True):
                ev = QKeyEvent(
                    QEvent.Type.KeyPress,
                    Qt.Key.Key_Return,
                    Qt.KeyboardModifier.NoModifier,
                )
                dlg.keyPressEvent(ev)
            self.assertEqual(len(clicks), 1)

            # When focus is elsewhere (e.g. search box), Enter must NOT trigger Start Audit
            with patch.object(dlg.start_btn, "hasFocus", return_value=False):
                ev2 = QKeyEvent(
                    QEvent.Type.KeyPress,
                    Qt.Key.Key_Return,
                    Qt.KeyboardModifier.NoModifier,
                )
                dlg.keyPressEvent(ev2)
            self.assertEqual(len(clicks), 1)

            dlg.close()

    def test_tag_lookup_rerun_resets_upper_list_and_previous_scan(self):
        """Re-Run Lookup clears previous scan results, upper list rows/combos, diffs, and cover state."""
        from unittest.mock import patch
        from PyQt6.QtWidgets import QComboBox
        from riffle.tag_lookup import LookupCandidate, TrackLookupResult
        from riffle.ui.dialogs.tag_lookup import TagLookupDialog

        _app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            t1 = Track(
                abs_path=str(Path(tmp) / "a.flac"),
                rel_path="a.flac",
                title="Old One",
                artist="Artist A",
                album_artist="Artist A",
                album="Album A",
                composer="",
                genre="",
                language="",
                comment="",
                year=None,
                raw_date="",
                track_num=1,
                disc_num=1,
                fmt="FLAC",
                is_lossless=True,
                is_hires=False,
                sample_rate=44100,
                bit_depth=16,
                bitrate=900,
                duration=180.0,
                size=1000,
            )
            t2 = dataclasses.replace(
                t1,
                abs_path=str(Path(tmp) / "b.flac"),
                rel_path="b.flac",
                title="Old Two",
                artist="Artist B",
                album_artist="Artist B",
                album="Album B",
            )
            cand1 = LookupCandidate(
                source="MusicBrainz",
                title="New One",
                artists=["Artist A"],
                album="Album A",
                original_date="2020-01-01",
                cover_url="https://example.invalid/1.jpg",
                score=92.0,
            )
            cand2 = LookupCandidate(
                source="Deezer",
                title="New Two",
                artists=["Artist B"],
                album="Album B",
                original_date="2021-02-02",
                score=88.0,
            )

            # 1. Multi-track dialog
            dlg = TagLookupDialog([t1, t2], auto_start=False)
            dlg.apply_lookup_results([
                TrackLookupResult(track=t1, query="q1", candidates=[cand1], selected_idx=0),
                TrackLookupResult(track=t2, query="q2", candidates=[cand2], selected_idx=0),
            ])
            self.assertTrue(dlg.apply_btn.isEnabled())
            self.assertIn("New One", dlg.tracks_table.item(0, 2).text())
            combo0 = dlg.tracks_table.cellWidget(0, 4)
            self.assertIsInstance(combo0, QComboBox)
            self.assertEqual(combo0.count(), 1)
            self.assertEqual(dlg.diff_table.item(0, 3).text(), "New One")

            with patch("riffle.ui.dialogs.tag_lookup.TagLookupWorker.start", return_value=None):
                dlg._start_lookup(force_deep=False)

            self.assertEqual(dlg.tracks_table.item(0, 2).text(), "Pending...")
            self.assertEqual(dlg.tracks_table.item(0, 3).text(), "—")
            self.assertEqual(dlg.tracks_table.item(1, 2).text(), "Pending...")
            self.assertEqual(combo0.count(), 0)
            self.assertEqual(dlg.diff_table.item(0, 3).text(), "")
            self.assertFalse(dlg.apply_btn.isEnabled())
            self.assertFalse(dlg._proposed_values)
            self.assertFalse(dlg._field_checked)
            self.assertFalse(dlg._cover_checked)

            # 1b. Checked-only lookup: uncheck row 0, re-run scans only row 1 and preserves row 0
            dlg._finish_worker_ui()
            dlg.apply_lookup_results([
                TrackLookupResult(track=t1, query="q1", candidates=[cand1], selected_idx=0),
                TrackLookupResult(track=t2, query="q2", candidates=[cand2], selected_idx=0),
            ])
            dlg._set_track_enabled_ui(0, False)
            with patch("riffle.ui.dialogs.tag_lookup.TagLookupWorker.start", return_value=None):
                dlg._start_lookup(force_deep=False)
            self.assertEqual([t.abs_path for t in dlg._worker.tracks], [t2.abs_path])
            self.assertIn("New One", dlg.tracks_table.item(0, 2).text())
            self.assertEqual(combo0.count(), 1)
            self.assertEqual(dlg.tracks_table.item(1, 2).text(), "Pending...")
            combo1 = dlg.tracks_table.cellWidget(1, 4)
            self.assertEqual(combo1.count(), 0)

            # Simulate worker finishing index 0 (which must map back to row 1)
            cand2_new = LookupCandidate(
                source="iTunes",
                title="Refreshed Two",
                artists=["Artist B"],
                album="Album B",
                original_date="2022-03-03",
                score=95.0,
            )
            dlg._on_worker_track_done(
                0,
                TrackLookupResult(track=t2, query="q2_new", candidates=[cand2_new], selected_idx=0),
            )
            self.assertIn("New One", dlg.tracks_table.item(0, 2).text())
            self.assertIn("Refreshed Two", dlg.tracks_table.item(1, 2).text())

            # 1c. 0 songs checked: no worker started
            dlg._finish_worker_ui()
            dlg._worker = None
            dlg._set_track_enabled_ui(1, False)
            with patch("riffle.ui.dialogs.tag_lookup.TagLookupWorker.start", return_value=None):
                dlg._start_lookup(force_deep=False)
            self.assertIsNone(dlg._worker)
            self.assertIn("No songs checked", dlg.summary_lbl.text())
            dlg.close()

            # 2. Single-track dialog
            dlg_single = TagLookupDialog([t1], auto_start=False)
            dlg_single.apply_lookup_results([
                TrackLookupResult(track=t1, query="q1", candidates=[cand1], selected_idx=0),
            ])
            self.assertEqual(dlg_single.candidates_table.rowCount(), 1)
            self.assertEqual(dlg_single.diff_table.item(0, 3).text(), "New One")

            with patch("riffle.ui.dialogs.tag_lookup.TagLookupWorker.start", return_value=None):
                dlg_single._start_lookup(force_deep=False)

            self.assertEqual(dlg_single.candidates_table.rowCount(), 0)
            self.assertEqual(dlg_single.diff_table.item(0, 3).text(), "")
            self.assertFalse(dlg_single.apply_btn.isEnabled())
            dlg_single.close()

    def test_quick_tag_to_file_handles_out_of_sync_and_selection_scope(self):
        """Quick Tag -> File opens out-of-sync edited tracks when selection is synced, and prompts when both are actionable."""
        from unittest.mock import patch
        from riffle.app import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_synced = root / "Artist S - Song S.flac"
            p_ed1 = root / "Old1.flac"
            p_ed2 = root / "Old2.flac"
            p_other = root / "OtherUnsynced.flac"
            for p in (p_synced, p_ed1, p_ed2, p_other):
                p.write_bytes(b"fLaC")

            def _mk(p: Path, artist: str, title: str) -> Track:
                return Track(
                    abs_path=str(p),
                    rel_path=p.name,
                    title=title,
                    artist=artist,
                    album_artist=artist,
                    album="Alb",
                    composer="",
                    genre="",
                    language="",
                    comment="",
                    year=None,
                    raw_date="",
                    track_num=1,
                    disc_num=1,
                    fmt="FLAC",
                    is_lossless=True,
                    is_hires=False,
                    sample_rate=44100,
                    bit_depth=16,
                    bitrate=900,
                    duration=180.0,
                    size=4,
                )

            tracks = [
                _mk(p_synced, "Artist S", "Song S"),
                _mk(p_ed1, "Artist 1", "New1"),
                _mk(p_ed2, "Artist 2", "New2"),
                _mk(p_other, "Artist O", "Other"),
            ]
            win = MainWindow()
            win.settings = QSettings(str(root / "test_org.ini"), QSettings.Format.IniFormat)
            win.library_root = str(root)
            win.settings.setValue("organize_pattern", "%artist% - %title%")
            win.settings.setValue("organize_base_dir", str(root))
            win.settings.setValue("organize_always_preview", False)
            win.settings.setValue("organize_remind_on_exit", False)
            win.model.set_tracks(tracks)
            win._pending_path_sync = {str(p_ed1), str(p_ed2)}
            win._refresh_tag_to_file_sync_badge()
            app.processEvents()

            # 1. Selection is already in sync + preview OFF -> runs Quick confirmation on the 2 out-of-sync tracks (not full preview)
            seen_quick_texts: list[str] = []

            def _fake_qmsg_exec(box_self):
                seen_quick_texts.append(box_self.text())
                return 0  # cancel

            with (
                patch.object(win, "selected_tracks", return_value=[tracks[0]]),
                patch.object(win, "_prompt_tag_to_file_scope") as mock_prompt,
                patch.object(win, "open_tag_to_file_for_out_of_sync") as mock_open_oos,
                patch("riffle.app.QMessageBox.exec", _fake_qmsg_exec),
            ):
                win.run_quick_tag_to_file()
                mock_prompt.assert_not_called()
                mock_open_oos.assert_not_called()
                self.assertEqual(len(seen_quick_texts), 1)
                self.assertIn("2", seen_quick_texts[0])
                self.assertIn("New1", seen_quick_texts[0])
                self.assertIn("New2", seen_quick_texts[0])

            # 1b. Selection is already in sync + preview ON -> opens full preview dialog for out-of-sync tracks
            win.settings.setValue("organize_always_preview", True)
            with (
                patch.object(win, "selected_tracks", return_value=[tracks[0]]),
                patch.object(win, "_prompt_tag_to_file_scope") as mock_prompt,
                patch.object(win, "open_tag_to_file_for_out_of_sync") as mock_open_oos,
            ):
                win.run_quick_tag_to_file()
                mock_prompt.assert_not_called()
                mock_open_oos.assert_called_once()
            win.settings.setValue("organize_always_preview", False)

            # 2. Selection is 1 of 2 out-of-sync tracks -> prompts for scope; choosing "pending" with preview OFF runs Quick confirmation for all 2
            seen_quick_texts.clear()
            with (
                patch.object(win, "selected_tracks", return_value=[tracks[1]]),
                patch.object(win, "_prompt_tag_to_file_scope", return_value="pending") as mock_prompt,
                patch.object(win, "open_tag_to_file_for_out_of_sync") as mock_open_oos,
                patch("riffle.app.QMessageBox.exec", _fake_qmsg_exec),
            ):
                win.run_quick_tag_to_file()
                mock_prompt.assert_called_once_with(2, 1)
                mock_open_oos.assert_not_called()
                self.assertEqual(len(seen_quick_texts), 1)
                self.assertIn("New1", seen_quick_texts[0])
                self.assertIn("New2", seen_quick_texts[0])

            # 3. Selection is a different actionable track -> prompts; dismissing (Esc / "") aborts cleanly
            with (
                patch.object(win, "selected_tracks", return_value=[tracks[3]]),
                patch.object(win, "_prompt_tag_to_file_scope", return_value="") as mock_prompt,
                patch.object(win, "open_tag_to_file_for_out_of_sync") as mock_open_oos,
                patch.object(win, "open_tag_to_file_dialog") as mock_open_dlg,
            ):
                win.run_quick_tag_to_file()
                mock_prompt.assert_called_once_with(2, 1)
                mock_open_oos.assert_not_called()
                mock_open_dlg.assert_not_called()

            # 4. Selection is the exact same set as pending + preview ON -> no scope prompt, opens out-of-sync preview
            win.settings.setValue("organize_always_preview", True)
            with (
                patch.object(win, "selected_tracks", return_value=[tracks[1], tracks[2]]),
                patch.object(win, "_prompt_tag_to_file_scope") as mock_prompt,
                patch.object(win, "open_tag_to_file_for_out_of_sync") as mock_open_oos,
            ):
                win.run_quick_tag_to_file()
                mock_prompt.assert_not_called()
                mock_open_oos.assert_called_once()

            win.close()

    def test_active_filters_orange_label_updates_and_clears(self):
        """Bottom status bar shows orange active filters beside stats with separator and hides when cleared."""
        from riffle.app import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "af_lbl.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.show()
            app.processEvents()
            self.assertEqual(win.active_filters_label.full_text(), "")
            self.assertEqual(win.stats_label.x(), 0)
            self.assertFalse(win._active_filters_sep.isVisible())
            self.assertIn("#d97706", win.active_filters_label.styleSheet())

            win.search_edit.setText("rock")
            win.apply_filters()
            app.processEvents()
            self.assertEqual(win.active_filters_label.full_text(), 'Active filter: Search: "rock"')

            win.year_from_edit.setText("1990")
            win.year_to_edit.setText("1999")
            win.audit_combo.setCurrentText("Edited This Session")
            win.apply_filters()
            app.processEvents()

            txt = win.active_filters_label.full_text()
            self.assertTrue(txt.startswith("Active filters: "))
            self.assertIn('Search: "rock"', txt)
            self.assertIn("Year: 1990–1999", txt)
            self.assertIn("Audit: Edited This Session", txt)
            self.assertIn(">Active filters:</span>", win.active_filters_label.text())
            self.assertIn(">&lt;&gt;</span>", win.active_filters_label.text())
            self.assertEqual(win.stats_label.x(), 0)
            self.assertTrue(win._active_filters_sep.isVisible())

            # Stats label dynamically grows its width as text gets longer
            short_w = win.stats_label.sizeHint().width()
            win.stats_label.setText("Showing 1,234 of 5,678 songs · 99h 59m · 123.4 GB · 42 selected")
            self.assertGreater(win.stats_label.sizeHint().width(), short_w)

            win.clear_filters()
            app.processEvents()
            self.assertEqual(win.active_filters_label.full_text(), "")
            self.assertEqual(win.stats_label.x(), 0)
            self.assertFalse(win._active_filters_sep.isVisible())
            win.close()

    def test_os_timestamps_columns_sorting_and_smart_search(self):
        """OS timestamps (Date Added / Date Modified) populate on scan, format, sort, and filter cleanly."""
        import time
        from datetime import datetime
        from riffle.ui.models import FilterCriteria, TrackFilterProxyModel, TrackTableModel
        from riffle.ui.common import format_timestamp
        from riffle.app import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "older.wav"
            f2 = root / "newer.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)

            now = time.time()
            old_mtime = now - 20 * 86400  # 20 days ago
            new_mtime = now - 3600        # 1 hour ago
            os.utime(f1, (old_mtime, old_mtime))
            os.utime(f2, (new_mtime, new_mtime))

            t_old = read_track_metadata(f1, root)
            t_new = read_track_metadata(f2, root)
            self.assertGreater(t_old.date_added, 0.0)
            self.assertGreater(t_new.date_added, 0.0)
            self.assertAlmostEqual(t_old.date_modified, old_mtime, delta=2.0)
            self.assertAlmostEqual(t_new.date_modified, new_mtime, delta=2.0)

            # Build deterministic tracks for sorting & smart search checks
            import dataclasses
            t_a = dataclasses.replace(t_old, title="Old Song", date_added=now - 15 * 86400, date_modified=now - 15 * 86400)
            t_b = dataclasses.replace(t_new, title="New Song", date_added=now - 1800, date_modified=now - 1800)

            model = TrackTableModel()
            model.set_tracks([t_a, t_b])
            self.assertEqual(model.COLUMNS[23], "Date Added")
            self.assertEqual(model.COLUMNS[24], "Date Modified")
            self.assertIn(23, model.DEFAULT_HIDDEN_COLS)
            self.assertIn(24, model.DEFAULT_HIDDEN_COLS)
            self.assertEqual(
                model.data(model.index(0, 23), Qt.ItemDataRole.DisplayRole),
                format_timestamp(t_a.date_added),
            )
            self.assertIn(
                format_timestamp(t_b.date_modified, include_seconds=True),
                model.data(model.index(1, 24), Qt.ItemDataRole.ToolTipRole),
            )

            proxy = TrackFilterProxyModel()
            proxy.setSourceModel(model)

            # Descending sort on Date Added puts New Song first
            proxy.sort(23, Qt.SortOrder.DescendingOrder)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "New Song")
            self.assertEqual(proxy.data(proxy.index(1, 1)), "Old Song")

            # Ascending sort on Date Modified puts Old Song first
            proxy.sort(24, Qt.SortOrder.AscendingOrder)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "Old Song")
            self.assertEqual(proxy.data(proxy.index(1, 1)), "New Song")

            # Smart Search: relative age & negation
            proxy.set_criteria(FilterCriteria(general="added:7d"))
            self.assertEqual(proxy.rowCount(), 1)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "New Song")

            proxy.set_criteria(FilterCriteria(general="-added:7d"))
            self.assertEqual(proxy.rowCount(), 1)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "Old Song")

            proxy.set_criteria(FilterCriteria(general="modified:24h"))
            self.assertEqual(proxy.rowCount(), 1)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "New Song")

            # Smart Search: exact ISO date
            today_str = datetime.fromtimestamp(t_b.date_added).strftime("%Y-%m-%d")
            proxy.set_criteria(FilterCriteria(general=f"added:{today_str}"))
            self.assertEqual(proxy.rowCount(), 1)
            self.assertEqual(proxy.data(proxy.index(0, 1)), "New Song")

            # MainWindow hides Date Added / Date Modified by default on fresh & upgraded settings
            settings = QSettings(str(root / "dates.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            self.assertTrue(win.table.isColumnHidden(23))
            self.assertTrue(win.table.isColumnHidden(24))
            win.close()

    def test_tag_to_file_copy_undo_redo_and_overwrite_safety(self):
        from unittest.mock import patch
        from riffle.organizer import (
            OrganizeWorker,
            UndoCopyOrganizeWorker,
            build_organize_plan,
        )
        from riffle.undo import FileCopyOrganizeAction

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "source"
            dst_base = root / "organized"
            fake_trash = root / "trash"
            src_dir.mkdir()
            dst_base.mkdir()
            fake_trash.mkdir()

            f_new = src_dir / "new_song.wav"
            f_over = src_dir / "existing_song.wav"
            _write_silent_wav(f_new, seconds=1)
            _write_silent_wav(f_over, seconds=1)

            pre_dir = dst_base / "Miles Davis" / "Kind of Blue"
            pre_existing = pre_dir / "01 - So What.wav"

            def _mk_trk(path: Path, artist: str, album: str, title: str, trk_no: int) -> Track:
                return Track(
                    abs_path=str(path.resolve()),
                    rel_path=path.name,
                    title=title,
                    artist=artist,
                    album_artist=artist,
                    album=album,
                    composer="",
                    genre="Rock",
                    language="English",
                    comment="",
                    year=1973,
                    raw_date="1973",
                    track_num=trk_no,
                    disc_num=1,
                    fmt="WAV",
                    is_lossless=True,
                    is_hires=False,
                    bitrate=1411,
                    sample_rate=44100,
                    bit_depth=16,
                    duration=1,
                    size=path.stat().st_size,
                    has_cover=False,
                )

            t_new = _mk_trk(f_new, "Pink Floyd", "DSOTM", "Time", 4)
            t_over = _mk_trk(f_over, "Miles Davis", "Kind of Blue", "So What", 1)

            plan = build_organize_plan(
                [t_new, t_over],
                base_dir=dst_base,
                pattern="%artist%/%album%/$num(%track%,2) - %title%",
                mode="copy",
                collision_policy="skip",
            )
            # Simulate a pre-existing file appearing at dst before copy executes
            pre_dir.mkdir(parents=True)
            _write_silent_wav(pre_existing, seconds=1)
            results = []
            worker = OrganizeWorker(
                plan=plan,
                mode="copy",
                prune_empty=False,
                protected_roots=[src_dir, dst_base],
            )
            worker.finished_organize.connect(results.append)
            worker.run()

            self.assertEqual(len(results), 1)
            res = results[0]
            self.assertEqual(res.succeeded, 1)
            self.assertEqual(res.failed, 1)

            copied_new = dst_base / "Pink Floyd" / "DSOTM" / "04 - Time.wav"
            self.assertTrue(copied_new.is_file())
            self.assertTrue(pre_existing.is_file())
            self.assertTrue(f_new.is_file())
            self.assertTrue(f_over.is_file())

            # Only the brand-new copy is tracked for Undo; overwritten pre-existing file is excluded
            self.assertEqual(
                res.copied_pairs,
                [(str(f_new.resolve()), str(copied_new.resolve()))],
            )

            # MainWindow._on_organize_finished pushes FileCopyOrganizeAction in copy mode
            settings = QSettings(str(root / "copy_undo.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win._on_organize_finished(res, "copy", str(dst_base), False, [str(src_dir), str(dst_base)])
            self.assertTrue(win.undo_manager.can_undo())
            self.assertIn("Tag → File Copy", win.undo_manager.undo_label())
            top_action = win.undo_manager.undo_history(1)[0]
            self.assertIsInstance(top_action, FileCopyOrganizeAction)
            win.close()

            def _fake_move_to_trash(p):
                src_p = Path(p)
                dst_p = fake_trash / src_p.name
                src_p.replace(dst_p)
                return True, str(dst_p)

            # Undo: moves newly created copy to Trash, prunes empty created folders, keeps original & dst_base
            undo_out = []
            with patch("riffle.organizer.move_path_to_trash", side_effect=_fake_move_to_trash):
                u_worker = UndoCopyOrganizeWorker(
                    copied_pairs=res.copied_pairs,
                    trashed_locs={},
                    protected_roots=[str(src_dir), str(dst_base)],
                    is_undo=True,
                )
                u_worker.finished_undo_copy.connect(lambda locs, pr, errs: undo_out.append((locs, pr, errs)))
                u_worker.run()

            self.assertEqual(len(undo_out), 1)
            locs, pruned, errs = undo_out[0]
            self.assertEqual(errs, [])
            self.assertFalse(copied_new.exists())
            self.assertFalse((dst_base / "Pink Floyd" / "DSOTM").exists())
            self.assertFalse((dst_base / "Pink Floyd").exists())
            self.assertTrue(dst_base.is_dir())
            self.assertTrue(f_new.is_file())
            self.assertTrue(pre_existing.is_file())
            self.assertTrue(Path(locs[str(copied_new.resolve())]).is_file())

            # Redo (Linux / normal path): restores directly from Trash
            redo_out = []
            r_worker = UndoCopyOrganizeWorker(
                copied_pairs=res.copied_pairs,
                trashed_locs=locs,
                protected_roots=[str(src_dir), str(dst_base)],
                is_undo=False,
            )
            r_worker.finished_undo_copy.connect(lambda l2, pr2, e2: redo_out.append((l2, pr2, e2)))
            r_worker.run()
            self.assertEqual(redo_out[0][2], [])
            self.assertTrue(copied_new.is_file())

            # Redo fallback (Windows Recycle Bin empty trash_loc): re-copies cleanly from original
            copied_new.unlink()
            redo_fb = []
            r_worker2 = UndoCopyOrganizeWorker(
                copied_pairs=res.copied_pairs,
                trashed_locs={str(copied_new.resolve()): ""},
                protected_roots=[str(src_dir), str(dst_base)],
                is_undo=False,
            )
            r_worker2.finished_undo_copy.connect(lambda l3, pr3, e3: redo_fb.append((l3, pr3, e3)))
            r_worker2.run()
            self.assertEqual(redo_fb[0][2], [])
            self.assertTrue(copied_new.is_file())
            self.assertTrue(f_new.is_file())

    def test_audit_batch_regression_guards(self):
        """Regression tests for critical/high audit fixes across search, organizer, cleaner, duplicates, replaygain, tag_lookup, spotify, crate, and quality dialog."""
        from unittest.mock import patch
        from riffle.cleaner import scan_for_junk_and_empty
        from riffle.duplicates import find_duplicates, track_quality_key
        from riffle.organizer import build_organize_plan, evaluate_pattern, sanitize_path_segment
        from riffle.player import _parse_rg_float
        from riffle.playlist import _collapse_posix_slashes
        from riffle.replaygain import parse_rsgain_tsv
        from riffle.spotify import match_spotify_tracks_to_library, parse_spotify_embed_html, SpotifyTrack
        from riffle.tag_lookup import (
            LookupCandidate,
            TagLookupRules,
            _extract_json_from_gemini_text,
            normalize_candidate_for_riffle,
        )
        from riffle.ui.search import parse_smart_search

        # 1. Smart search boundary dates must not raise OverflowError/OSError
        for q in ("added:9999-12-31", "modified:9999-12-31", "added:>=9999-12-31", "added:99999999999999999999999d"):
            parsed = parse_smart_search(q)
            self.assertIsNotNone(parsed)

        # 2. Organizer: collision_policy='rename' resolving to src must not crash on dict.add()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "Track.wav"
            f2 = root / "Track (1).wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)
            t1 = dataclasses.replace(read_track_metadata(f1, root), title="Track")
            t2 = dataclasses.replace(read_track_metadata(f2, root), title="Track")
            plan = build_organize_plan([t1, t2], root, "%title%", mode="move", collision_policy="rename")
            self.assertEqual(len(plan.items), 2)
            self.assertEqual(plan.items[1].status, "unchanged")

            # Windows reserved names & backslash pattern evaluation
            self.assertEqual(sanitize_path_segment("CON"), "CON_")
            self.assertEqual(sanitize_path_segment("aux.flac"), "aux_.flac")
            ev_bs = evaluate_pattern(r"%artist%\%title%", dataclasses.replace(t1, artist="Pink Floyd"), base_dir=root)
            self.assertEqual(ev_bs.error, "")
            self.assertEqual(ev_bs.dst.parent.name, "Pink Floyd")

            # 3. Cleaner: macOS AppleDouble ._*.flac must be flagged as os_junk, not real audio
            junk_dir = root / "MacJunk"
            junk_dir.mkdir()
            apple_double = junk_dir / "._01 - Song.flac"
            apple_double.write_bytes(b"\x00\x05\x16\x07")
            cands = scan_for_junk_and_empty(junk_dir, include_empty=False, include_os_junk=True, include_orphan=False)
            self.assertEqual([c.path for c in cands], [apple_double])

            # 4. Duplicates: lossy bitrate beats sample rate; symlink deduplicated in favor of real file
            mp3_320 = dataclasses.replace(t1, is_lossless=False, is_hires=False, bitrate=320, sample_rate=44100)
            mp3_128 = dataclasses.replace(t2, is_lossless=False, is_hires=False, bitrate=128, sample_rate=48000)
            self.assertGreater(track_quality_key(mp3_320), track_quality_key(mp3_128))
            sym = root / "a.wav"
            sym.symlink_to(f1)
            t_sym = read_track_metadata(sym, root)
            self.assertEqual(find_duplicates([t1, t_sym], mode="exact_sha256"), [])

            # 5. ReplayGain TSV: failed track with colliding basename must not steal succeeded track's row
            d1 = root / "Disc1"
            d2 = root / "Disc2"
            d1.mkdir()
            d2.mkdir()
            p1 = d1 / "01.wav"
            p2 = d2 / "01.wav"
            _write_silent_wav(p1, seconds=1)
            _write_silent_wav(p2, seconds=1)
            tr1 = read_track_metadata(p1, root)
            tr2 = read_track_metadata(p2, root)
            tsv = f"Filename\tLoudness (LUFS)\tGain (dB)\tPeak\n{p1.resolve()}\t-14.0\t-4.00\t0.950000\n"
            rg_res = parse_rsgain_tsv(tsv, [tr1, tr2], "Album", album_mode=False)
            self.assertEqual(rg_res[0].status, "OK")
            self.assertNotEqual(rg_res[1].status, "OK")

        # 6. Tag Lookup: trailing grounding citations + non-OST Various Artists preservation
        self.assertEqual(_extract_json_from_gemini_text('[{"title": "Time"}]\nSources: [1] [2]'), [{"title": "Time"}])
        va_cand = LookupCandidate(
            source="musicbrainz",
            title="Song",
            artists=["Artist A"],
            album_artist="Various Artists",
            album="Best of 90s",
            is_soundtrack=False,
        )
        norm_va = normalize_candidate_for_riffle(va_cand, TagLookupRules())
        self.assertEqual(norm_va["album_artist"], "Various Artists")

        # 7. Spotify: entity:null raises ValueError (not AttributeError); 3-letter tokens & 'the' stop-word
        from riffle.spotify import _artist_tokens

        null_html = '<script id="__NEXT_DATA__" type="application/json">{"props":{"pageProps":{"state":{"data":{"entity":null}}}}}</script>'
        with self.assertRaises(ValueError):
            parse_spotify_embed_html(null_html, "abc")
        self.assertEqual(_artist_tokens("The Beatles"), {"beatles"})
        self.assertEqual(_artist_tokens("The Weeknd"), {"weeknd"})
        self.assertEqual(_artist_tokens("The Beatles") & _artist_tokens("The Weeknd"), set())

        # 8. Player scientific-notation RG float & UNC slash preservation
        self.assertAlmostEqual(_parse_rg_float("1.23e-05"), 1.23e-5)
        self.assertAlmostEqual(_parse_rg_float(".985"), 0.985)
        self.assertEqual(_collapse_posix_slashes("//server/share//music//a.flac"), "//server/share/music/a.flac")

        # 9. Model mark_trashed_paths ignores non-loaded paths (Copy Undo safety) & CratePanel._last_snapshot sync
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "01.wav"
            f2 = root / "02.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)
            t1 = read_track_metadata(f1, root)
            t2 = read_track_metadata(f2, root)
            settings = QSettings(str(root / "audit_ui.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.model.set_tracks([t1])
            win.model.mark_trashed_paths({str(root / "external_copy.wav")})
            self.assertEqual(win.model.trashed_count(), 0)

            win.crate_panel.add_tracks([t1, t2])
            win.crate_panel.remove_by_paths({t1.abs_path})
            self.assertEqual([t.abs_path for t in win.crate_panel._last_snapshot], [t2.abs_path])
            win.close()

    def test_pass2_audit_regression_guards(self):
        """Regression tests for Pass 2 critical/high audit fixes across tagging, QThread cleanup, file ops, cleaner, replaygain, quality, playlist, and UI."""
        import errno
        import os
        import time
        from unittest.mock import patch
        from PyQt6.QtCore import QThread
        from PyQt6.QtWidgets import QLineEdit
        from mutagen.id3 import COMM, ID3, RVA2
        from riffle.cleaner import CleanCandidate, CleanExecuteWorker
        from riffle.file_ops import restore_from_trash
        from riffle.organizer import _is_same_file_case_diff, sanitize_path_segment
        from riffle.playlist import detect_common_path_prefix
        from riffle.quality import analyze_mastering_and_integrity
        from riffle.replaygain import scan_group_rsgain
        from riffle.tag_editor import _apply_id3_changes, _apply_raw_tag_changes_to_audio, validate_new_tag_key
        from riffle.tag_lookup import _extract_json_from_gemini_text
        from riffle.ui.common import _ORPHANED_THREADS, cleanup_qthread
        from riffle.ui.dialogs.tags import AllTagsDialog

        app = QApplication.instance() or QApplication([])

        # 1. cleanup_qthread keeps slow orphaned QThread alive until finished (prevents PyQt6 SIGABRT)
        class _SlowThread(QThread):
            def run(self):
                time.sleep(0.08)

        st = _SlowThread()
        st.start()
        cleanup_qthread(st, timeout_ms=5)
        self.assertIn(st, _ORPHANED_THREADS)
        st.wait(2000)
        app.processEvents()
        self.assertNotIn(st, _ORPHANED_THREADS)

        # 2. ID3 RVA2 sibling preservation on single-field gain or peak edit
        tags = ID3()
        tags.add(RVA2(desc="track", channel=1, gain=-6.5, peak=0.987654))
        _apply_id3_changes(tags, {"rg_track_gain": "-5.00 dB"})
        self.assertEqual(str(tags["TXXX:REPLAYGAIN_TRACK_GAIN"].text[0]), "-5.00 dB")
        self.assertEqual(str(tags["TXXX:REPLAYGAIN_TRACK_PEAK"].text[0]), "0.987654")

        tags2 = ID3()
        tags2.add(RVA2(desc="track", channel=1, gain=-6.5, peak=0.987654))
        _apply_id3_changes(tags2, {"rg_track_peak": "0.950000"})
        self.assertEqual(str(tags2["TXXX:REPLAYGAIN_TRACK_PEAK"].text[0]), "0.950000")
        self.assertEqual(str(tags2["TXXX:REPLAYGAIN_TRACK_GAIN"].text[0]), "-6.50 dB")

        # 3. COMM/USLT key normalization + colon-in-desc preservation
        ok, norm_k, _ = validate_new_tag_key("COMM:Note", "id3")
        self.assertTrue(ok)
        self.assertEqual(norm_k, "COMM:Note:eng")
        ok2, norm_k2, _ = validate_new_tag_key("COMM:foo:bar:eng", "id3")
        self.assertTrue(ok2)
        self.assertEqual(norm_k2, "COMM:foo:bar:eng")

        class _FakeID3Audio:
            def __init__(self, t):
                self.tags = t

        tags3 = ID3()
        tags3.add(COMM(encoding=3, lang="eng", desc="foo:bar", text=["old"]))
        _apply_raw_tag_changes_to_audio(_FakeID3Audio(tags3), {"COMM:foo:bar:eng": "new"}, [])
        self.assertIn("COMM:foo:bar:eng", tags3)
        self.assertEqual(str(tags3["COMM:foo:bar:eng"].text[0]), "new")

        # 4. Gemini JSON extraction ignores leading [1] and [MusicBrainz] citations
        self.assertEqual(
            _extract_json_from_gemini_text('Per source [1], here is metadata: {"title": "Time"}'),
            {"title": "Time"},
        )
        self.assertEqual(
            _extract_json_from_gemini_text('Based on [MusicBrainz]: [{"title": "Time"}]'),
            [{"title": "Time"}],
        )

        # 5. Organizer: Windows reserved name with trailing space before dot + cross-dir hardlink guard
        self.assertEqual(sanitize_path_segment("CON .mp3"), "CON _.mp3")

        # 6. UNC playlist common prefix preservation
        self.assertEqual(
            detect_common_path_prefix([
                r"\\server\share\Music\A\01.flac",
                r"\\server\share\Music\B\02.flac",
            ]),
            r"\\server\share\Music",
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 7. restore_from_trash cross-device fallback on read-only (0o444) file + broken symlink guard
            trash_f = root / "trashed_ro.wav"
            _write_silent_wav(trash_f, seconds=1)
            os.chmod(trash_f, 0o444)
            orig_f = root / "restored_ro.wav"
            real_replace = os.replace

            def _exdev_once(src, dst):
                if Path(src) == trash_f and Path(dst) == orig_f:
                    raise OSError(errno.EXDEV, "Invalid cross-device link")
                return real_replace(src, dst)

            with patch("os.replace", side_effect=_exdev_once):
                restore_from_trash(orig_f, trash_f)
            self.assertTrue(orig_f.is_file())
            self.assertFalse(trash_f.exists())
            os.chmod(orig_f, 0o644)

            broken = root / "broken_link.wav"
            broken.symlink_to(root / "nonexistent_target.wav")
            trash_f2 = root / "trashed2.wav"
            _write_silent_wav(trash_f2, seconds=1)
            with self.assertRaises(FileExistsError):
                restore_from_trash(broken, trash_f2)

            # 8. Cross-dir hardlink is not misclassified as case-only diff
            dir_a = root / "DirA"
            dir_b = root / "DirB"
            dir_a.mkdir()
            dir_b.mkdir()
            ha = dir_a / "song.wav"
            hb = dir_b / "song.wav"
            _write_silent_wav(ha, seconds=1)
            os.link(ha, hb)
            self.assertFalse(_is_same_file_case_diff(ha, hb))

            # 9. Cleaner TOCTOU guard skips dir with symlink; empty trash_loc (Windows) still recorded
            empty_with_sym = root / "EmptyWithSym"
            empty_with_sym.mkdir()
            (empty_with_sym / "sub_link").symlink_to(dir_a)
            junk_f = root / ".DS_Store"
            junk_f.write_bytes(b"junk")

            done_args = []
            w_clean = CleanExecuteWorker(
                [
                    CleanCandidate(empty_with_sym, "empty_dir", "empty", 0, default_checked=True),
                    CleanCandidate(junk_f, "os_junk", "junk", 4, default_checked=True),
                ],
                protected_roots=[root],
            )
            w_clean.finished_clean.connect(lambda tp, rd, errs: done_args.append((tp, rd, errs)))
            with patch("riffle.cleaner.move_path_to_trash", return_value=(True, "")):
                w_clean.run()
            self.assertEqual(len(done_args), 1)
            tp, _rd, errs = done_args[0]
            self.assertTrue(any("EmptyWithSym" in e for e in errs))
            self.assertEqual(tp, [(str(junk_f), "")])

            # 10. ReplayGain Windows >28k cmdline album_mode fallback does not NameError on detect_ffmpeg
            fake_tracks = [
                dataclasses.replace(read_track_metadata(ha, root), abs_path=str(root / f"{'x' * 150}_{i}.wav"))
                for i in range(220)
            ]
            with (
                patch("riffle.replaygain.sys.platform", "win32"),
                patch("riffle.replaygain._find_bundled_rg_binary", return_value="/usr/bin/ffmpeg"),
                patch("riffle.replaygain.scan_group_ffmpeg", return_value=[]) as mock_ff,
            ):
                res_rg = scan_group_rsgain(fake_tracks, "BigAlbum", album_mode=True)
            self.assertEqual(res_rg, [])
            mock_ff.assert_called_once()

            # 11. Audio Quality Check does not falsely flag a clean file named "Corrupt.wav"
            corrupt_named = root / "01 - Corrupt.wav"
            _write_silent_wav(corrupt_named, seconds=1)
            mast = analyze_mastering_and_integrity(str(corrupt_named), "WAV")
            self.assertNotEqual(mast["integrity_status"], "Corrupt")

            # 12. MainListSnapshotAction undo preserves trashed state + F2 inline Ctrl+Z + AllTagsDialog duplicate guard
            f1 = root / "01.wav"
            f2 = root / "02.wav"
            _write_silent_wav(f1, seconds=1)
            _write_silent_wav(f2, seconds=1)
            t1 = read_track_metadata(f1, root)
            t2 = read_track_metadata(f2, root)
            settings = QSettings(str(root / "pass2_ui.ini"), QSettings.Format.IniFormat)
            win = MainWindow(settings=settings)
            win.model.set_tracks([t1, t2])
            win.model.mark_trashed_paths({t1.abs_path})
            win.clear_scan()
            self.assertEqual(win.model.trashed_count(), 0)
            win.undo_last_action()
            self.assertTrue(win.model.is_trashed(t1.abs_path))
            self.assertFalse(win.model.is_trashed(t2.abs_path))

            # Inline F2 editor Ctrl+Z must undo text inside QLineEdit
            win.show()
            win.table.setFocus()
            title_col = win.model.COLUMNS.index("Title")
            target_proxy_row = 0
            for pr in range(win.proxy.rowCount()):
                sr = win.proxy.mapToSource(win.proxy.index(pr, 0)).row()
                tr_p = win.model.track_at(sr)
                if tr_p is not None and tr_p.abs_path == t2.abs_path:
                    target_proxy_row = pr
                    break
            idx_title = win.proxy.index(target_proxy_row, title_col)
            win.table.setCurrentIndex(idx_title)
            win.table.edit(idx_title)
            app.processEvents()
            editor = QApplication.focusWidget()
            self.assertIsInstance(editor, QLineEdit)
            orig_txt = editor.text()
            editor.insert("XYZ")
            self.assertEqual(editor.text(), "XYZ")
            win._on_undo_shortcut()
            self.assertEqual(editor.text(), orig_txt)
            win.close()

            # AllTagsDialog re-adding deleted key updates existing row in place
            at_dlg = AllTagsDialog(t1, library_root=root)
            at_dlg._rows = [
                {
                    "key": "GENRE",
                    "label": "GENRE",
                    "value": "Rock",
                    "orig_value": "Rock",
                    "editable": True,
                    "is_new": False,
                    "deleted": True,
                }
            ]
            at_dlg.add_tag_entry("GENRE", "Jazz")
            self.assertEqual(len([r for r in at_dlg._rows if r["key"] == "GENRE"]), 1)
            self.assertFalse(at_dlg._rows[0]["deleted"])
            self.assertEqual(at_dlg._rows[0]["value"], "Jazz")
            _as, _ad, _bs, bd = at_dlg._compute_diff()
            self.assertEqual(bd, [])
            at_dlg.close()

            # TagToFileDialog._on_finished updates self.tracks with moved_pairs without crashing
            from riffle.organizer import OrganizeResult
            from riffle.ui.dialogs.tags import TagToFileDialog

            ttf_dlg = TagToFileDialog(
                tracks=[t1, t2],
                settings=settings,
                library_root=str(root),
            )
            moved_dst = root / "Moved" / "01.wav"
            moved_dst.parent.mkdir(exist_ok=True)
            f1.rename(moved_dst)
            ttf_dlg._run_mode = "move"
            ttf_dlg._run_base_dir = str(root)
            ttf_dlg._run_prune = False
            ttf_dlg._run_protected = [str(root)]
            ttf_dlg._on_finished(
                OrganizeResult(
                    succeeded=1,
                    moved_pairs=[(t1.abs_path, moved_dst)],
                    cancelled=True,
                )
            )
            self.assertEqual(ttf_dlg.tracks[0].abs_path, str(moved_dst.resolve()))
            self.assertEqual(ttf_dlg.tracks[0].rel_path, "Moved/01.wav")
            ttf_dlg.close()

    def test_pass3_audit_regression_guards(self):
        """Regression tests for Pass 3 full-codebase audit fixes."""
        import tempfile
        from unittest.mock import patch

        from PyQt6.QtCore import QEvent, QSettings
        from PyQt6.QtWidgets import QApplication

        from riffle.app import MainWindow
        from riffle.file_ops import is_inside_folder
        from riffle.organizer import evaluate_pattern, is_absolute_pattern
        from riffle.playlist import _format_extinf, analyze_playlist_repair, format_track_path
        from riffle.replaygain import parse_rsgain_tsv
        from riffle.scanner import ITUNES_INTERNAL_COMMENTS, Track, read_track_metadata
        from riffle.spotify import extract_spotify_playlist_id, parse_spotify_csv
        from riffle.tag_editor import MetadataWriteWorker, _apply_raw_tag_changes_to_audio, read_all_track_tags
        from riffle.tag_lookup import (
            LookupCandidate,
            TagLookupRules,
            lookup_single_track,
            normalize_candidate_for_riffle,
            parse_musicbrainz_recordings,
        )
        from riffle.ui.dialogs.library_tools import ReplayGainDialog
        from riffle.ui.dialogs.quality import AudioQualityDialog
        from riffle.ui.models import FilterCriteria, TrackFilterProxyModel, TrackTableModel

        app = QApplication.instance() or QApplication([])

        # 1. Scanner typo fixed
        self.assertIn("accuraterip", ITUNES_INTERNAL_COMMENTS)
        self.assertNotIn("accurateip", ITUNES_INTERNAL_COMMENTS)

        # 2. Organizer: Windows UNC & ~\ patterns + long filename preserving extension
        self.assertTrue(is_absolute_pattern(r"\\NAS\Music\%artist%\%title%"))
        self.assertTrue(is_absolute_pattern(r"~\Music\%title%"))
        long_trk = Track(
            abs_path="/tmp/sample.flac",
            rel_path="sample.flac",
            title="A" * 260 + ".flac",
            artist="Artist",
            album="Album",
            album_artist="Artist",
            composer="",
            genre="",
            language="",
            comment="",
            year=2024,
            raw_date="2024",
            track_num=1,
            track_total=1,
            disc_num=None,
            disc_total=None,
            fmt="FLAC",
            bitrate=1000,
            sample_rate=44100,
            bit_depth=16,
            is_lossless=True,
            is_hires=False,
            duration=10,
            size=1000,
            has_cover=False,
        )
        ev = evaluate_pattern("%title%", long_trk, base_dir="/tmp")
        self.assertIsNotNone(ev.dst)
        self.assertTrue(str(ev.dst).endswith(".flac"))
        self.assertLessEqual(len(ev.dst.name.encode("utf-8")), 240)

        # 3. Isolate Ctrl+I matches 2nd+ values in '; '-separated tags
        model = TrackTableModel()
        proxy = TrackFilterProxyModel()
        proxy.setSourceModel(model)
        t_multi = dataclasses.replace(long_trk, abs_path="/tmp/m1.flac", genre="Rock; Pop", artist="Alpha; Beta")
        t_other = dataclasses.replace(long_trk, abs_path="/tmp/m2.flac", genre="Jazz", artist="Gamma")
        model.set_tracks([t_multi, t_other])
        proxy.set_criteria(FilterCriteria(isolate_field="genre", isolate_value="Pop"))
        self.assertEqual(proxy.rowCount(), 1)
        proxy.set_criteria(FilterCriteria(isolate_field="artist", isolate_value="Beta"))
        self.assertEqual(proxy.rowCount(), 1)

        # 4. Playlist: #EXTINF strips newlines, format_track_path normalizes prefix slashes
        t_nl = dataclasses.replace(long_trk, artist="Line1\nLine2", title="Song\r\nName")
        extinf = _format_extinf(t_nl)
        self.assertNotIn("\n", extinf)
        self.assertNotIn("\r", extinf)
        self.assertEqual(
            format_track_path(t_nl, r"D:\Music", separator_mode="/"),
            "D:/Music/sample.flac",
        )

        # 5. ReplayGain parse_rsgain_tsv rejects nan/inf
        tsv_nan = "Filename\tAlbum\tTrack Gain\tTrack Peak\n/tmp/sample.flac\tAlb\tnan\t0.5\n"
        rg_res = parse_rsgain_tsv(tsv_nan, [long_trk], "Alb", album_mode=False)
        self.assertEqual(len(rg_res), 1)
        self.assertTrue(rg_res[0].status.startswith("Error"))

        # 6. Spotify multi-prefix URLs, legacy URIs, and cp1252 CSV fallback
        pid = "37i9dQZF1DXcBWIGoYBM5M"
        self.assertEqual(
            extract_spotify_playlist_id(f"https://open.spotify.com/intl-en/user/spotify/playlist/{pid}"),
            pid,
        )
        self.assertEqual(extract_spotify_playlist_id(f"spotify:user:someone:playlist:{pid}"), pid)

        # 7. Auto-Tagger: MusicBrainz date specificity + vinyl track position + co-composer OST + merge guard
        mb_payload = {
            "recordings": [
                {
                    "title": "Test Song",
                    "artist-credit": [{"name": "Test Artist"}],
                    "length": 200000,
                    "releases": [
                        {
                            "id": "rel-1",
                            "title": "Original Album",
                            "date": "1973-03-01",
                            "release-group": {
                                "id": "rg-1",
                                "primary-type": "Album",
                                "first-release-date": "1973-03-01",
                            },
                            "media": [{"position": 1, "track-count": 8, "track": [{"number": "A1", "position": 1}]}],
                        },
                        {
                            "id": "rel-2",
                            "title": "Original Album",
                            "date": "1973",
                            "release-group": {
                                "id": "rg-2",
                                "primary-type": "Album",
                                "first-release-date": "1973",
                            },
                            "media": [],
                        },
                    ],
                }
            ]
        }
        mb_cands = parse_musicbrainz_recordings(mb_payload)
        self.assertTrue(mb_cands)
        self.assertEqual(mb_cands[0].original_date, "1973-03-01")
        self.assertEqual(mb_cands[0].track_num, 1)

        duo_cand = LookupCandidate(
            source="Gemini",
            title="Hand Covers Bruise",
            artists=["Trent Reznor", "Atticus Ross"],
            composers=["Trent Reznor", "Atticus Ross"],
            album_composers=["Trent Reznor", "Atticus Ross"],
            album="The Social Network",
            is_soundtrack=True,
            is_multi_composer_ost=False,
        )
        norm_duo = normalize_candidate_for_riffle(duo_cand, TagLookupRules())
        self.assertEqual(norm_duo["album_artist"], "Trent Reznor & Atticus Ross")

        # Cross-provider merge must not merge two unrelated Latin artists with same title "Home"
        c_mb = LookupCandidate(source="MusicBrainz", title="Home", artists=["Edward Sharpe"], score=82.0)
        c_it = LookupCandidate(source="iTunes", title="Home", artists=["Michael Buble"], cover_url="https://x/y.jpg", score=80.0)
        with (
            patch("riffle.tag_lookup.search_musicbrainz", return_value=[c_mb]),
            patch("riffle.tag_lookup.search_itunes", return_value=[c_it]),
            patch("riffle.tag_lookup.search_deezer", return_value=[]),
        ):
            res_merge = lookup_single_track(
                dataclasses.replace(long_trk, title="Home", artist="Edward Sharpe"),
                source="free_all",
                rules=TagLookupRules(),
            )
        self.assertFalse(any(c.source.startswith("Merged") for c in res_merge.candidates))

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            # cp1252 CSV
            csv_p = root / "sp.csv"
            csv_p.write_bytes("Track Name,Artist Name(s),Album Name\nCafé,Beyoncé,Renaissance\n".encode("cp1252"))
            sp_res = parse_spotify_csv(csv_p)
            self.assertEqual(sp_res.tracks[0].title, "Café")
            self.assertEqual(sp_res.tracks[0].artist, "Beyoncé")

            # Playlist repair Tier 1 rejects broken local absolute path when playlist is local absolute
            lib_dir = root / "new_lib"
            lib_dir.mkdir()
            song = lib_dir / "Song.wav"
            song2 = lib_dir / "Song2.wav"
            _write_silent_wav(song, seconds=1)
            _write_silent_wav(song2, seconds=1)
            trk_song = read_track_metadata(song, lib_dir)
            trk_song2 = read_track_metadata(song2, lib_dir)
            pl_local = root / "local.m3u8"
            pl_local.write_text(
                f"#EXTM3U\n{trk_song.abs_path}\n/old_mount/new_lib/Song2.wav\n",
                encoding="utf-8",
            )
            rep = analyze_playlist_repair(pl_local, [trk_song, trk_song2], library_root=lib_dir)
            self.assertEqual(rep.entries[0].status, "ok")
            self.assertEqual(rep.entries[1].status, "matched_high")

            # Single-song moved-folder DAP playlist must trim fallback prefix to device root (no folder doubling)
            from riffle.playlist import format_repaired_track_path

            dap_lib = root / "Library"
            dap_album = dap_lib / "Nat King Cole" / "Sings For Two In Love"
            dap_album.mkdir(parents=True)
            dap_song = dap_album / "05 - Autumn Leaves - Remastered 1987 - Nat King Cole.wav"
            _write_silent_wav(dap_song, seconds=1)
            trk_dap = read_track_metadata(dap_song, dap_lib)
            pl_dap = root / "dap_moved.m3u8"
            pl_dap.write_text(
                "#EXTM3U\n"
                "#EXTINF:161,Nat King Cole - Autumn Leaves - Remastered 1987\n"
                "/storage/emulated/0/Music/Library/Nat King Cole/Sings For Two In Love(E)/"
                "05 - Autumn Leaves - Remastered 1987 - Nat King Cole.wav\n",
                encoding="utf-8",
            )
            rep_dap = analyze_playlist_repair(pl_dap, [trk_dap], library_root=dap_lib)
            self.assertEqual(rep_dap.path_style, "custom_prefix")
            self.assertEqual(rep_dap.prefix, "/storage/emulated/0/Music/Library")
            self.assertEqual(rep_dap.entries[0].status, "matched_high")
            repaired_line = format_repaired_track_path(rep_dap.entries[0].matched_track, rep_dap)
            self.assertEqual(
                repaired_line,
                "/storage/emulated/0/Music/Library/Nat King Cole/Sings For Two In Love/"
                "05 - Autumn Leaves - Remastered 1987 - Nat King Cole.wav",
            )

            # ReplayGainDialog._cleanup_on_close uses finished_write (no AttributeError)
            settings = QSettings(str(root / "pass3.ini"), QSettings.Format.IniFormat)
            rg_dlg = ReplayGainDialog([trk_song], settings=settings, library_root=lib_dir)
            rg_dlg.remove_worker = MetadataWriteWorker(
                [trk_song], library_root=lib_dir, tag_changes={"rg_track_gain": ""}
            )
            rg_dlg._cleanup_on_close()
            self.assertIsNone(rg_dlg.remove_worker)

            # AudioQualityDialog disables Space shortcut when search_edit has focus
            aq_dlg = AudioQualityDialog([trk_song], [trk_song], [trk_song], settings=settings, auto_start=False)
            aq_dlg.eventFilter(aq_dlg.search_edit, QEvent(QEvent.Type.FocusIn))
            self.assertTrue(all(not sc.isEnabled() for sc in aq_dlg._search_conflicting_shortcuts))
            aq_dlg.eventFilter(aq_dlg.search_edit, QEvent(QEvent.Type.FocusOut))
            self.assertTrue(all(sc.isEnabled() for sc in aq_dlg._search_conflicting_shortcuts))
            aq_dlg.close()

            # MainWindow: _on_tracks_moved remaps _isolate_value for 'paths' & TrashFilesAction restores Crate
            win = MainWindow(settings=settings)
            win.library_root = str(lib_dir)
            win.model.set_tracks([trk_song])
            win.crate_panel.set_tracks_snapshot([trk_song])
            win._on_quality_isolate([trk_song.abs_path])
            moved_song = lib_dir / "Song_Moved.wav"
            song.rename(moved_song)
            win._on_tracks_moved([(trk_song.abs_path, moved_song)])
            self.assertEqual(win._isolate_value, str(moved_song.resolve()))
            self.assertEqual(win.proxy.rowCount(), 1)
            # Trash & undo restores track back into The Crate
            trash_copy = root / "trashed_song.wav"
            moved_song.rename(trash_copy)
            moved_trk = win.model.track_at(0)
            win._on_quality_trashed(
                [moved_trk.abs_path],
                trashed_pairs=[(moved_trk.abs_path, str(trash_copy))],
            )
            self.assertEqual(win.crate_panel.count(), 0)
            win.undo_last_action()
            self.assertEqual(win.crate_panel.count(), 1)
            self.assertEqual(win.crate_panel.tracks()[0].abs_path, moved_trk.abs_path)
            win.close()

            # is_inside_folder returns False cleanly on OSError
            with patch.object(Path, "resolve", side_effect=OSError("ELOOP")):
                self.assertFalse(is_inside_folder(root / "a", root))

            # Opus RFC 7845 R128_*_GAIN write & read roundtrip (-18 LUFS <-> -23 LUFS Q7.8)
            import shutil as _shutil
            import subprocess as _subprocess
            import mutagen as _mutagen
            from riffle.tag_editor import atomic_update_track_tags

            if _shutil.which("ffmpeg"):
                opus_f = lib_dir / "rg_test.opus"
                _subprocess.run(
                    [
                        "ffmpeg", "-nostdin", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                        "-c:a", "libopus", str(opus_f),
                    ],
                    stdin=_subprocess.DEVNULL,
                    stdout=_subprocess.DEVNULL,
                    stderr=_subprocess.DEVNULL,
                    check=True,
                )
                trk_opus = read_track_metadata(opus_f, lib_dir)
                updated_opus = atomic_update_track_tags(
                    trk_opus,
                    {"rg_track_gain": "-6.50 dB", "rg_album_gain": "-7.00 dB"},
                    lib_dir,
                )
                raw_opus = _mutagen.File(str(opus_f), easy=False)
                self.assertEqual(raw_opus.tags.get("r128_track_gain"), ["-2944"])
                self.assertEqual(raw_opus.tags.get("r128_album_gain"), ["-3072"])
                self.assertNotIn("replaygain_track_gain", raw_opus.tags)
                self.assertEqual(updated_opus.rg_track_gain, "-6.50 dB")
                self.assertEqual(updated_opus.rg_album_gain, "-7.00 dB")


if __name__ == "__main__":
    unittest.main()
