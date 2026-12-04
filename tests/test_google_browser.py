"""Explicit browser/live acceptance checks, separate from mocked parser tests."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from PySide6.QtGui import QImage


@pytest.mark.parametrize("challenge", [False, True])
def test_qt_browser_executes_javascript(request, tmp_path, challenge):
    if not request.config.getoption("--run-browser"):
        pytest.skip(
            "Enable --run-browser to run Qt WebEngine outside restricted process sandboxes"
        )
    html = tmp_path / "render.html"
    challenge_html = '<form id="captcha-form">Verification</form>' if challenge else ""
    html.write_text(
        "<html><body>"
        + challenge_html
        + """<script>
setTimeout(function() {
 document.body.innerHTML = '<a href="https://www.google.com/imgres?imgurl=https%3A%2F%2Fexample.test%2Frendered.png">result</a>';
}, 1200);
</script></body></html>"""
    )
    environment = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_QUICK_BACKEND="software",
        QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-dev-shm-usage",
    )
    script = """
from PySide6.QtWidgets import QMainWindow
from src.plugins.parsers.image.google.browser import main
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
    prefix = "DICT2FLASHCARDS_GOOGLE_RESULTS="
    messages = [
        line[len(prefix) :]
        for line in result.stdout.splitlines()
        if line.startswith(prefix)
    ]
    assert result.returncode == 0 and messages, result.stderr
    assert json.loads(messages[-1]) == {
        "urls": ["https://example.test/rendered.png"],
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


def test_google_live_search_download_and_save(request, tmp_path, monkeypatch):
    if not request.config.getoption("--run-google-live"):
        pytest.skip(
            "Enable --run-google-live for real Google search and image downloads"
        )
    # The browser must remain visible if Google asks for verification/sign-in.
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    from src.consts import ParserType
    from src.plugins.parsers.image.google import main as google
    from src.plugins_loading.wrappers import (
        BatchGeneratorWrapper,
        ExternalDataGenerator,
    )
    from src.ui.media import fetch_bytes, save_images

    monkeypatch.setitem(google.config, "browser_fallback", True)
    monkeypatch.setitem(google.config, "browser_timeout", 180)
    monkeypatch.setitem(google.config, "timeout", 10)
    query = request.config.getoption("--google-query")
    generator = ExternalDataGenerator(
        BatchGeneratorWrapper(ParserType.web, "google", google.config, google.get)
    )
    batch = generator.get(6, word=query)
    assert batch, "Google returned no results"
    urls = [url for group in batch for url in group.result]
    errors = [group.error_message for group in batch if group.error_message]
    assert urls, errors
    failures = []
    for url in urls:
        try:
            picture = QImage.fromData(fetch_bytes(url, timeout=15))
            assert not picture.isNull(), "Returned URL did not decode as an image"
            assert picture.width() >= 100 and picture.height() >= 100, (
                "Returned image is only a tiny preview/icon"
            )
            paths = save_images(
                [(url, picture)], lambda source: "google-result.png", tmp_path
            )
            assert not QImage(paths[0]).isNull()
            (tmp_path / "acceptance.json").write_text(
                json.dumps(
                    {
                        "query": query,
                        "returned_urls": urls,
                        "downloaded_url": url,
                        "saved_image": paths[0],
                    },
                    indent=2,
                )
            )
            print(
                f"Live Google query {query!r}: {len(urls)} URLs; {picture.width()}x{picture.height()} image saved to {paths[0]}"
            )
            return
        except Exception as exc:
            failures.append(f"{url}: {exc}")
    pytest.fail("No returned Google image could be downloaded: " + "\n".join(failures))


def test_loaded_google_results_do_not_require_background_recaptcha():
    from bs4 import BeautifulSoup
    from src.plugins.parsers.image.google.browser import page_state

    soup = BeautifulSoup(
        '<title>test - Google Search</title><div id="search">Images</div><iframe src="https://www.google.com/recaptcha/api2/anchor" hidden></iframe>',
        "html.parser",
    )
    assert (
        page_state(
            "https://www.google.com/search?q=test&udm=2",
            soup,
            ["https://example.test/image.jpg"],
        )
        == "results"
    )
    assert (
        page_state("https://www.google.com/search?q=test&udm=2", soup, []) == "loading"
    )


def test_google_verification_state_clears_after_challenge():
    from bs4 import BeautifulSoup
    from src.plugins.parsers.image.google.browser import page_state

    challenge = BeautifulSoup('<form id="captcha-form"></form>', "html.parser")
    results = BeautifulSoup(
        '<title>test - Google Search</title><div id="search">Images</div>',
        "html.parser",
    )
    assert (
        page_state("https://www.google.com/sorry/index", challenge, [])
        == "verification"
    )
    assert (
        page_state(
            "https://www.google.com/search?q=test&udm=2",
            results,
            ["https://example.test/image.jpg"],
        )
        == "results"
    )
    assert (
        page_state("https://www.google.com/search?q=test&udm=2", results, [])
        == "loading"
    )
