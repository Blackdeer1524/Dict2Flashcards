import copy
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from src.configuration import VALIDATION_SCHEME
from src.consts import ParserType, TypedParserName
from src.plugins.language_packages import eng
from src.plugins.themes import dark
from src.plugins_loading.wrappers import BatchGeneratorWrapper, WebCardGenerator
from src.plugins_management.config_management import Config


def pytest_addoption(parser):
    parser.addoption(
        "--run-browser",
        action="store_true",
        help="Run the Qt WebEngine JavaScript integration check",
    )
    parser.addoption(
        "--run-google-live",
        action="store_true",
        help="Run a real Google Images search and image download; may require verification",
    )
    parser.addoption(
        "--google-query",
        default="ellipse",
        help="Query for the live Google Images acceptance test",
    )
    parser.addoption(
        "--run-forvo-live",
        action="store_true",
        help="Run a real Forvo search and audio download; may require verification",
    )
    parser.addoption(
        "--forvo-query", default="test", help="Query for the live Forvo acceptance test"
    )
    parser.addoption(
        "--forvo-language",
        default="en",
        help="Language for the live Forvo acceptance test",
    )


class MemoryConfig(Config):
    def save(self):
        pass

    def load(self):
        pass


class Chains(dict):
    def __init__(self):
        super().__init__(
            word_parsers={}, sentence_parsers={}, image_parsers={}, audio_getters={}
        )

    def save(self):
        pass


class Plugins:
    def __init__(self):
        for name in (
            "web_word_parsers",
            "web_sent_parsers",
            "web_image_parsers",
            "web_audio_getters",
        ):
            setattr(self, name, SimpleNamespace(loaded=["fake"]))
        self.local_word_parsers = self.local_audio_getters = SimpleNamespace(loaded=[])
        self.themes = SimpleNamespace(loaded=["dark"])
        self.language_packages = SimpleNamespace(loaded=["eng"])
        self.card_processors = SimpleNamespace(loaded=["Anki"])
        self.deck_saving_formats = SimpleNamespace(
            loaded=["json_deck_cards", "json_deck_audio", "csv", "anki_package"]
        )
        self.word_result = [
            {"word": "lookup", "examples": ["an example"], "custom": {"keep": True}}
        ]
        self.sentence_action = lambda word: [f"{word} sentence"]
        self.audio_action = lambda word: [("https://example.test/one.mp3", "one")]
        self.image_action = lambda word: []
        self.exports = []

    def get_language_package(self, name):
        return eng

    def get_theme(self, name):
        return dark

    def get_card_generator(self, parser_info, chain_data):
        return WebCardGenerator(
            lambda word: (copy.deepcopy(self.word_result), ""),
            "fake",
            MemoryConfig({}, ""),
            "fake schema",
        )

    def batch(self, kind):
        def generate(word, card_data):
            size = yield
            values = (
                self.sentence_action(word)
                if kind == "sentence"
                else self.audio_action(word)
                if kind == "audio"
                else self.image_action(word)
            )
            while len(values) > size:
                result, values = values[:size], values[size:]
                size = yield result, ""
            return values, ""

        def image_generator(word):
            return generate(word, None)

        initializer = image_generator if kind == "image" else generate
        return BatchGeneratorWrapper(
            ParserType.web, "fake", MemoryConfig({}, ""), initializer
        )

    def get_sentence_parser(self, **kwargs):
        return self.batch("sentence")

    def get_image_parser(self, **kwargs):
        return self.batch("image")

    def get_audio_getter(self, **kwargs):
        return self.batch("audio")

    def get_card_processor(self, name):
        from src.plugins.saving.card_processors import Anki

        return Anki

    def get_deck_saving_formats(self, name):
        def save(deck, status, path, *args):
            self.exports.append((name, status, path, deck.get_card_data(status)))

        return SimpleNamespace(save=save, config=MemoryConfig({}, ""))


@pytest.fixture
def environment(tmp_path, monkeypatch):
    import src.application as application

    monkeypatch.setattr(application, "HISTORY_FILE_PATH", tmp_path / "history.json")
    deck = tmp_path / "deck.json"
    deck.write_text(
        '[ ["[custom]", {"word": "first", "examples": ["first sentence"], "custom": {"keep": true}}], ["[custom]", {"word": "second", "examples": ["second sentence"]}] ]'
    )
    config = MemoryConfig(copy.deepcopy(VALIDATION_SCHEME), "")
    config["directories"] = {
        "media_dir": str(tmp_path),
        "last_open_file": str(deck),
        "last_save_dir": str(tmp_path),
    }
    for kind in ("word", "sentence", "image"):
        config["scrappers"][kind] = {"type": "web", "name": "fake"}
    config["scrappers"]["audio"] = {"type": "default", "name": ""}
    return config, Plugins(), Chains()


@pytest.fixture
def window(qtbot, environment, monkeypatch):
    from src.ui.window import App

    app = App(*environment, start_hotkeys=False)
    app.reported_errors = []
    monkeypatch.setattr(app, "report_error", app.reported_errors.append)
    qtbot.addWidget(
        app, before_close_func=lambda widget: setattr(widget, "_force_close", True)
    )
    app.show()
    yield app
    qtbot.waitUntil(
        lambda: not app.jobs.busy and not app.media_jobs.busy, timeout=10000
    )
    app.binder.stop()
    app.autosave.stop()
    app._force_close = True
    app.close()
