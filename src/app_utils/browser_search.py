"""Run interactive provider searches on a separate Qt GUI thread/process."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys


def run_browser(module, provider, profile_name, word, timeout, prefix, key, extra=()):
    from src.consts.paths import CONFIGURATIONS_DIR, ROOT_DIR

    profile = CONFIGURATIONS_DIR / "browser_profiles" / profile_name
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    environment = os.environ.copy()
    environment.setdefault("QT_QUICK_BACKEND", "software")
    flags = environment.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    environment["QTWEBENGINE_CHROMIUM_FLAGS"] = (
        flags + " --disable-gpu --disable-dev-shm-usage"
    )
    command = [
        sys.executable,
        "-m",
        module,
        "--query",
        word,
        "--timeout",
        str(timeout),
        "--profile",
        str(profile),
        *extra,
    ]
    try:
        result = subprocess.run(
            command,
            cwd=ROOT_DIR,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(1, timeout) + 10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"[{provider}] Browser search failed: {exc}"
    for line in reversed(result.stdout.splitlines()):
        if line.startswith(prefix):
            try:
                payload = json.loads(line[len(prefix) :])
                results, error = payload[key], payload["error"]
                if isinstance(results, list) and isinstance(error, str):
                    return results, error
            except (ValueError, KeyError, TypeError):
                break
    return (
        [],
        f"[{provider}] The Qt browser could not start or did not return results. "
        + result.stderr[-1000:],
    )


def browser_main(
    provider,
    profile_name,
    search_url,
    inspect_page,
    prefix,
    key,
    ready=None,
    show_loading=True,
):
    """inspect_page returns (current state, results, error), without running JS."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--language", default="en")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--url")  # Local pages for browser regression tests.
    parser.add_argument("--html-output", type=Path)
    arguments = parser.parse_args()

    from bs4 import BeautifulSoup
    from PySide6.QtCore import QElapsedTimer, QTimer, QUrl
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import (
        QApplication,
        QLabel,
        QMainWindow,
        QSizePolicy,
        QVBoxLayout,
        QWidget,
    )

    application = QApplication.instance() or QApplication([])
    application.setApplicationName("Dict2Flashcards " + provider)
    application.setQuitOnLastWindowClosed(False)
    output = {key: [], "error": ""}
    finished, checking = False, False
    previous_results = None
    load_time, stable_time = QElapsedTimer(), QElapsedTimer()
    load_time.start()
    stable_time.start()
    state = "loading"

    def finish(results, error):
        nonlocal finished
        if not finished:
            finished = True
            output.update({key: results, "error": error})
            application.quit()

    class Window(QMainWindow):
        def closeEvent(self, event):
            finish(
                [],
                f"[{provider}] Browser search was closed before results were available.",
            )
            event.accept()

    window = Window()
    window.setWindowTitle(provider + " · " + arguments.query)
    window.resize(1000, 750)
    central = QWidget()
    layout = QVBoxLayout(central)
    notice = QLabel(f"Loading {provider}…")
    notice.setWordWrap(True)
    notice.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
    layout.addWidget(notice)
    view = QWebEngineView()
    layout.addWidget(view, 1)
    window.setCentralWidget(central)

    profile = QWebEngineProfile(
        "dict2flashcards-" + profile_name.replace("_", "-"), window
    )
    arguments.profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile.setPersistentStoragePath(str(arguments.profile))
    profile.setCachePath(str(arguments.profile / "cache"))

    class Page(QWebEnginePage):
        def createWindow(self, window_type):
            return self

    page = Page(profile, view)
    view.setPage(page)

    def inspect(html):
        nonlocal checking, previous_results, state
        checking = False
        if finished:
            return
        soup = BeautifulSoup(html, "html.parser")
        current_state, results, error = inspect_page(
            page.url().toString(), soup, arguments
        )
        if current_state != state or results != previous_results:
            stable_time.restart()
        state = current_state
        previous_results = results
        instructions = {
            "signin": f"{provider} requires sign-in. Sign in on the page below, or close this window to cancel.",
            "verification": f"{provider} requires verification. Complete the challenge below to continue.",
            "consent": f"{provider} requires a consent choice. Choose your preferences below to continue.",
        }
        if state in instructions:
            notice.setText(instructions[state])
            if not window.isVisible():
                window.show()
                window.raise_()
                window.activateWindow()
            return
        if not show_loading and window.isVisible():
            window.hide()
        if arguments.html_output:
            arguments.html_output.write_text(html, encoding="utf-8")
        notice.setText("Collecting results…" if results else f"Loading {provider}…")
        settled = stable_time.elapsed() >= 1800 and load_time.elapsed() >= 4500
        if (
            settled
            and (results or state == "error")
            and (ready is None or ready(results, load_time.elapsed()))
        ):
            finish(results, error)

    def check():
        nonlocal checking
        if not checking and not finished:
            checking = True
            page.toHtml(inspect)

    timer = QTimer(window)
    timer.setInterval(600)
    timer.timeout.connect(check)
    timer.start()

    def expired():
        message = (
            "Sign-in was not completed before the browser timeout."
            if state == "signin"
            else "Verification was not completed before the browser timeout."
            if state == "verification"
            else "A consent choice was not completed before the browser timeout."
            if state == "consent"
            else "No results were supplied before the browser timeout."
        )
        finish([], f"[{provider}] " + message)

    for kind in (signal.SIGINT, signal.SIGTERM):
        signal.signal(
            kind, lambda *_: finish([], f"[{provider}] Browser search was cancelled.")
        )
    QTimer.singleShot(round(max(1, arguments.timeout) * 1000), expired)
    page.load(QUrl(arguments.url or search_url(arguments)))
    if show_loading:
        window.show()
    else:
        # Give the hidden WebEngine view a normal viewport for page layout.
        window.ensurePolished()
        window.layout().activate()
    application.exec()
    timer.stop()
    view.setPage(None)
    page.deleteLater()
    application.processEvents()
    print(prefix + json.dumps(output), flush=True)
    return 0
