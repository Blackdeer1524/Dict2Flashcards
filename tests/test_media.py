from pathlib import Path
from unittest.mock import Mock

import pytest
import requests
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from src.ui import media


def image(color="red"):
    result = QImage(20, 10, QImage.Format.Format_RGB32)
    result.fill(color)
    return result


def test_image_search_fetches_pages_and_restarts_using_word_only(
    window, qtbot, monkeypatch
):
    from PySide6.QtCore import QBuffer, QIODevice
    from src.app_utils.image_utils import ImageSearch

    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image().save(buffer, "PNG")
    payload = bytes(buffer.data())
    queries = []

    def urls(word):
        queries.append(word)
        return [f"https://example.test/{word}/{index}.png" for index in range(2)]

    window.plugins.image_action = urls
    monkeypatch.setattr(
        "src.app_utils.image_utils.fetch_bytes", lambda url, timeout, retries: payload
    )
    window.config["image_search"].update(n_rows=1, n_images_in_row=1)
    dialog = ImageSearch(
        window, window.session, window.jobs, window.media_jobs, window.lang, "test", {}
    )
    qtbot.addWidget(dialog, before_close_func=lambda widget: widget.accept())

    def wait():
        qtbot.waitUntil(
            lambda: (
                not dialog.pending
                and not window.jobs.busy
                and not window.media_jobs.busy
            )
        )
        assert not dialog.status.text()

    dialog.start()
    wait()
    assert len(dialog.images) == 1
    dialog.show_more()
    wait()
    assert len(dialog.images) == 2
    assert queries == ["test"]
    dialog.show_more()
    wait()
    assert not dialog.more.isEnabled()
    dialog.query.setText("another")
    dialog.restart()
    wait()
    assert queries == ["test", "another"]
    assert [source for source, _ in dialog.images] == [
        "https://example.test/another/0.png"
    ]
    dialog.commit()
    wait()


def test_timeout_retries_original_url(monkeypatch):
    request = Mock(side_effect=[requests.Timeout(), Mock(content=b"image")])
    monkeypatch.setattr(media.requests, "get", request)
    assert media.fetch_bytes("https://example.test/image", 1, 1) == b"image"
    assert [call.args[0] for call in request.call_args_list] == [
        "https://example.test/image"
    ] * 2


def test_failed_staging_preserves_old_images(tmp_path):
    original = tmp_path / "one.png"
    image().save(str(original))
    before = original.read_bytes()
    with pytest.raises(OSError):
        media.save_images(
            [("one", image("blue")), ("two", QImage())],
            lambda source: source + ".png",
            tmp_path,
        )
    assert original.read_bytes() == before
    assert not (tmp_path / "two.png").exists()
    assert not list(tmp_path.glob(".image-backup-*"))


def test_failed_commit_rolls_back(tmp_path, monkeypatch):
    for name in ("one.png", "two.png"):
        image().save(str(tmp_path / name))
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    replace = media.os.replace
    failed = False

    def fail_once(source, destination):
        nonlocal failed
        if Path(destination).name == "two.png" and not failed:
            failed = True
            raise OSError("disk failed")
        return replace(source, destination)

    monkeypatch.setattr(media.os, "replace", fail_once)
    with pytest.raises(OSError):
        media.save_images(
            [("one", image("blue")), ("two", image("green"))],
            lambda source: source + ".png",
            tmp_path,
        )
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_local_audio_cross_directory_and_cached_copy(tmp_path):
    source = tmp_path / "local.mp3"
    source.write_bytes(b"audio")
    destination = tmp_path / "media" / "saved.mp3"
    media.atomic_audio("local", str(source), str(destination))
    assert destination.read_bytes() == source.read_bytes()
    cached = tmp_path / "cache.mp3"
    media.atomic_audio("web", "unused", str(cached), cache=source)
    assert cached.read_bytes() == b"audio"
    assert source.exists()


def test_image_close_saves_and_save_failure_remains_open(window, qtbot, monkeypatch):
    from src.app_utils.image_utils import ImageSearch

    dialog = ImageSearch(
        window, window.session, window.jobs, window.media_jobs, window.lang, "word", {}
    )
    qtbot.addWidget(dialog)
    dialog.add_image("source", image(), True)
    dialog.show()
    saved = []
    dialog.saved.connect(saved.append)
    monkeypatch.setattr(
        "src.app_utils.image_utils.save_images",
        Mock(side_effect=OSError("failed write")),
    )
    dialog.reject()
    qtbot.waitUntil(lambda: not dialog.saving)
    assert dialog.isVisible()
    assert not saved
    assert "failed write" in dialog.status.text()
    dialog.add_image("unused", image())
    dialog.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    # An empty selection still commits on Escape/window close.
    monkeypatch.setattr("src.app_utils.image_utils.save_images", lambda *args: [])
    dialog.close()
    qtbot.waitUntil(lambda: bool(saved))
    assert saved == [[]]
    assert not dialog.isVisible()


def test_bulk_audio_local_copy_and_deduplication(window, qtbot, tmp_path):
    from src.app_utils.audio_utils import AudioDownloader

    source = tmp_path / "source.mp3"
    source.write_bytes(b"audio")
    destination = tmp_path / "output.mp3"
    dialog = AudioDownloader(
        window,
        window.media_jobs,
        window.lang,
        {"timeout": 1, "request_delay": 0},
        tmp_path,
    )
    qtbot.addWidget(dialog)
    completed = []
    dialog.completed.connect(completed.append)
    dialog.download_audio(
        [
            {
                "audio_src_type": ["local", "local"],
                "audio_src": [str(source), str(source)],
                "audio_saving_paths": [str(destination), str(destination)],
            }
        ]
    )
    qtbot.waitUntil(lambda: bool(completed))
    assert completed == [True]
    assert destination.read_bytes() == b"audio"
    assert dialog.progress.value() == 100


def test_bulk_audio_cancel_waits_for_inflight_write(
    window, qtbot, tmp_path, monkeypatch
):
    import threading
    from src.app_utils.audio_utils import AudioDownloader

    entered, release = threading.Event(), threading.Event()

    def slow(*args):
        entered.set()
        release.wait(5)
        return "file.mp3"

    monkeypatch.setattr("src.app_utils.audio_utils.atomic_audio", slow)
    dialog = AudioDownloader(
        window,
        window.media_jobs,
        window.lang,
        {"timeout": 1, "request_delay": 0},
        tmp_path,
    )
    qtbot.addWidget(dialog)
    completed = []
    dialog.completed.connect(completed.append)
    dialog.download_audio(
        [
            {
                "audio_src_type": ["web"],
                "audio_src": ["url"],
                "audio_saving_paths": [str(tmp_path / "result.mp3")],
            }
        ]
    )
    qtbot.waitUntil(entered.is_set)
    dialog.reject()
    assert not completed
    release.set()
    qtbot.waitUntil(lambda: bool(completed))
    assert completed == [False]


def test_clipboard_and_file_urls_use_qt(window, qtbot, qapp, tmp_path):
    from PySide6.QtCore import QMimeData, QUrl
    from src.app_utils.image_utils import ImageSearch

    dialog = ImageSearch(
        window, window.session, window.jobs, window.media_jobs, window.lang, "word", {}
    )
    qtbot.addWidget(dialog)
    qapp.clipboard().setImage(image())
    dialog.paste_image()
    assert len(dialog.images) == 1
    assert dialog.list.item(0).checkState() == Qt.CheckState.Checked
    path = tmp_path / "with spaces.png"
    image("blue").save(str(path))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    dialog._ingest(mime)
    assert len(dialog.images) == 2
    dialog.commit()
    qtbot.waitUntil(lambda: not window.jobs.busy and not window.media_jobs.busy)
