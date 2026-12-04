"""Local browser checks and an explicit, unmocked Forvo acceptance test."""

import base64
import json
import os
import subprocess
import sys
from types import SimpleNamespace

from bs4 import BeautifulSoup
import pytest


@pytest.mark.parametrize("challenge", [False, True])
def test_forvo_qt_browser_returns_recordings_after_verification(
    request, tmp_path, challenge
):
    if not request.config.getoption("--run-browser"):
        pytest.skip(
            "Enable --run-browser to run Qt WebEngine outside restricted process sandboxes"
        )
    encoded = base64.b64encode(b"folder/pronunciation.mp3").decode()
    result_html = f"""<div id="language-container-en"><ul class="pronunciations-list">
      <li><span onclick="Play(1,'{encoded}','','');"></span><span class="info">Pronunciation by speaker</span></li>
      </ul></div>"""
    html = tmp_path / "forvo.html"
    challenge_html = (
        '<form id="challenge-form">Verification</form>' if challenge else ""
    )
    html.write_text(
        "<html><body>" + challenge_html + "<script>"
        "setTimeout(function() {document.body.innerHTML = "
        + json.dumps(result_html)
        + ";}, 1200);"
        "</script></body></html>"
    )
    environment = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-dev-shm-usage",
    )
    script = """
from PySide6.QtWidgets import QMainWindow
from src.plugins.parsers.audio.web.forvo.browser import main
original_show, original_hide = QMainWindow.show, QMainWindow.hide
def show(window):
    original_show(window)
    print("BROWSER_VISIBILITY=shown", flush=True)
def hide(window):
    original_hide(window)
    print("BROWSER_VISIBILITY=hidden", flush=True)
QMainWindow.show, QMainWindow.hide = show, hide
raise SystemExit(main())
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            "--query",
            "test",
            "--language",
            "en",
            "--timeout",
            "8",
            "--profile",
            str(tmp_path / "profile"),
            "--url",
            html.as_uri(),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
    )
    prefix = "DICT2FLASHCARDS_FORVO_RESULTS="
    messages = [
        line[len(prefix) :]
        for line in result.stdout.splitlines()
        if line.startswith(prefix)
    ]
    assert result.returncode == 0 and messages, result.stderr
    assert json.loads(messages[-1]) == {
        "records": [
            [
                "https://audio00.forvo.com/mp3/folder/pronunciation.mp3",
                "Pronunciation by speaker",
            ]
        ],
        "error": "",
    }
    visibility = [
        line
        for line in result.stdout.splitlines()
        if line.startswith("BROWSER_VISIBILITY=")
    ]
    assert visibility == (
        ["BROWSER_VISIBILITY=shown", "BROWSER_VISIBILITY=hidden"] if challenge else []
    )


def test_forvo_browser_background_challenge_frame_does_not_hide_results():
    from src.plugins.parsers.audio.web.forvo.browser import inspect_page

    encoded = base64.b64encode(b"sample.mp3").decode()
    soup = BeautifulSoup(
        f"""<div id="language-container-en"><ul><li onclick="Play(1,'{encoded}','','');"></li></ul></div>
                            <iframe src="https://challenges.cloudflare.com/" hidden></iframe>""",
        "html.parser",
    )
    state, records, error = inspect_page(
        "https://forvo.com/word/test/", soup, SimpleNamespace(language="en")
    )
    assert state == "results" and len(records) == 1 and not error


def test_forvo_live_search_download_save_and_decode(
    request, tmp_path, monkeypatch, qtbot, window
):
    if not request.config.getoption("--run-forvo-live"):
        pytest.skip(
            "Enable --run-forvo-live for real Forvo search, audio download, and decoding"
        )
    from PySide6.QtCore import Qt, QUrl
    from PySide6.QtMultimedia import QAudioDecoder
    from src.consts import ParserType
    from src.app_utils.decks import SavedDataDeck as S
    from src.plugins.parsers.audio.web.forvo import main as forvo
    from src.plugins_loading.wrappers import (
        BatchGeneratorWrapper,
        ExternalDataGenerator,
    )
    from src.ui.media import atomic_audio

    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setitem(forvo.config, "browser_fallback", True)
    monkeypatch.setitem(forvo.config, "browser_timeout", 180)
    monkeypatch.setitem(forvo.config, "timeout", 10)
    monkeypatch.setitem(
        forvo.config, "language_code", request.config.getoption("--forvo-language")
    )
    forvo.CACHED_RESULT.clear()
    query = request.config.getoption("--forvo-query")
    plugin = BatchGeneratorWrapper(ParserType.web, "forvo", forvo.config, forvo.get)
    generator = ExternalDataGenerator(plugin)
    batch = generator.get(4, word=query, card_data={"word": query})
    records = [record for group in batch or [] for record in group.result]
    assert records, [group.error_message for group in batch or []]
    # Display the real returned pronunciations through the asynchronous editor
    # path as well, using the provider's parsed-result cache on the second call.
    window.session.generators["audio"] = ExternalDataGenerator(plugin)
    monkeypatch.setitem(window.config["extern_audio_placer"], "n_audios_per_batch", 1)
    editor = window.editor
    editor.update_parsers()
    editor.audio_query.setText(query)
    editor.load_audio()
    qtbot.waitUntil(lambda: not window.jobs.busy, timeout=10000)
    assert [item.data()[1] for item in editor.audio_items()] == [records[0][0]]
    assert editor.audio_model.item(0).text() == f"[web] forvo: {query}"
    if len(records) > 1:
        editor.load_audio()
        qtbot.waitUntil(lambda: not window.jobs.busy, timeout=10000)
        assert [item.data()[1] for item in editor.audio_items()] == [
            record[0] for record in records[:2]
        ]
    selected = next(editor.audio_items())
    selected.setCheckState(Qt.CheckState.Checked)
    saved_data = editor.collect(auto_audio=False)[S.ADDITIONAL_DATA][S.AUDIO_DATA]
    assert saved_data[S.AUDIO_SRCS] == [records[0][0]]
    editor.previewRequested.disconnect()
    previews = []
    editor.previewRequested.connect(previews.append)
    editor.preview_audio(selected.index())
    assert previews[0][1] == records[0][0]
    failures = []
    for url, description in records:
        try:
            path = atomic_audio("web", url, tmp_path / "forvo-result.mp3", timeout=15)
            decoder = QAudioDecoder()
            samples, errors = [], []
            decoder.bufferReady.connect(
                lambda: samples.append(decoder.read().sampleCount())
            )
            decoder.error.connect(lambda *_: errors.append(decoder.errorString()))
            decoder.setSource(QUrl.fromLocalFile(path))
            decoder.start()
            qtbot.waitUntil(lambda: bool(samples or errors), timeout=10000)
            decoder.stop()
            assert samples and samples[0] > 0, errors
            (tmp_path / "acceptance.json").write_text(
                json.dumps(
                    {
                        "query": query,
                        "language": forvo.config["language_code"],
                        "returned_recordings": records,
                        "downloaded_url": url,
                        "description": description,
                        "saved_audio": path,
                        "decoded_samples": samples[0],
                        "editor_paging_selection_preview": True,
                    },
                    indent=2,
                )
            )
            print(
                f"Live Forvo query {query!r}: {len(records)} recordings; saved and decoded {path} ({samples[0]} samples)"
            )
            return
        except Exception as exc:
            failures.append(f"{url}: {exc}")
    pytest.fail(
        "No Forvo recording could be downloaded and decoded: " + "\n".join(failures)
    )
