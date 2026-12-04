import threading

from PySide6.QtWidgets import QFileDialog
from src.ui.dialogs import ConfigDialog, SettingsDialog
from conftest import MemoryConfig


def test_config_defaults_and_cancel_do_not_mutate_plugin(window, qtbot):
    config = MemoryConfig({"value": (1, [int], [])}, "docs", {"value": 5})
    dialog = ConfigDialog(window, "plugin", config)
    qtbot.addWidget(dialog)
    dialog.text.setPlainText('{"value": 1}')
    dialog.reject()
    assert config["value"] == 5


def test_config_validation_and_save(window, qtbot):
    config = MemoryConfig({"value": (1, [int], [])}, "docs", {"value": 5})
    dialog = ConfigDialog(window, "plugin", config)
    qtbot.addWidget(dialog)
    dialog.text.setPlainText('{"value": "bad"}')
    dialog.save()
    assert config["value"] == 5
    assert dialog.error.text()
    dialog.text.setPlainText('{"value": 7}')
    dialog.save()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert config["value"] == 7


def test_capture_delivered_from_background_thread(window, qtbot, qapp):
    qapp.clipboard().setText("captured text")
    worker = threading.Thread(target=lambda: window.captured.emit("sentence"))
    worker.start()
    worker.join()
    qtbot.waitUntil(
        lambda: any(
            text.toPlainText() == "captured text" for _, text in window.editor.sentences
        )
    )


def test_startup_directory_cancellation(qtbot, environment, monkeypatch):
    from src.ui.window import App

    config, plugins, chains = environment
    config["directories"]["media_dir"] = ""
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: "")
    window = App(config, plugins, chains, start_hotkeys=False)
    qtbot.addWidget(window)
    assert not window.ready
    assert window._force_close


def test_settings_saves_anki_without_changing_protocol(window, qtbot):
    dialog = SettingsDialog(window)
    qtbot.addWidget(dialog)
    dialog.anki_deck.setText("Deck")
    dialog.anki_field.setText("Word")
    dialog.save()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert window.config["anki"] == {"deck": "Deck", "field": "Word"}
