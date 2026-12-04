import copy
import threading

from PySide6.QtCore import Qt
from src.app_utils.decks import CardStatus, SavedDataDeck as S
from src.consts import CardFields as F


def test_first_card_and_navigation(window):
    assert window.editor.word.text() == "first"
    window.navigate(1)
    assert window.editor.word.text() == "second"
    assert window.session.saved.get_card_status_stats(CardStatus.SKIP) == 1
    window.navigate(-1)
    assert window.editor.word.text() == "first"
    assert window.session.saved.get_card_status_stats(CardStatus.SKIP) == 0
    window.navigate(-100)
    assert window.editor.word.text() == "first"


def test_commit_preserves_unknown_fields_and_metadata(window, qtbot):
    window.editor.choose_sentence(0)
    window.editor.user_tags.setText("tag")
    window.editor.set_images(["shared.png"])
    window.save_and_refresh()
    qtbot.waitUntil(lambda: not window._commit_pending)
    assert window.editor.word.text() == "second"
    saved = window.session.saved[0]
    assert saved[S.CARD_DATA]["custom"]["keep"]
    assert saved[S.ADDITIONAL_DATA][S.USER_TAGS] == "tag"
    assert saved[S.ADDITIONAL_DATA][S.SAVED_IMAGES_PATHS] == ["shared.png"]


def test_empty_sentence_uses_word_and_bury(window):
    window.editor.choose_sentence(1)
    assert window.editor.collect()[F.sentences] == ["first"]
    window.bury()
    assert window.session.saved.get_card_status_stats(CardStatus.BURY) == 1
    assert window.session.saved[0][S.CARD_DATA][F.sentences] == ["first sentence"]
    assert window.editor.word.text() == "second"


def test_stale_sentence_result_is_discarded(window, qtbot):
    entered, release = threading.Event(), threading.Event()

    def blocked(word):
        entered.set()
        release.wait(5)
        return ["stale sentence"]

    window.plugins.sentence_action = blocked
    window.editor.load_sentences()
    qtbot.waitUntil(entered.is_set)
    window.navigate(1)
    release.set()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert all(
        text.toPlainText() != "stale sentence" for _, text in window.editor.sentences
    )
    assert window.editor.fetch_sentences.isEnabled()


def test_lookup_and_exports(window, qtbot):
    window.define_word("lookup")
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert window.editor.word.text() == "lookup"
    window.editor.choose_sentence(0)
    window.save_and_refresh()
    window.save_files(notify=False)
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert {name for name, *_ in window.plugins.exports} == {
        "anki_package",
        "json_deck_audio",
        "json_deck_cards",
    }


def test_audio_policies_and_saved_edit_missing_metadata(window):
    session = window.session
    dictionary = [("web", "dictionary", "d.mp3")]
    external = [("web", "external1", "e1.mp3"), ("local", "external2", "e2.mp3")]
    expected = {
        "off": [],
        "first_default_audio": dictionary,
        "all_default_audios": dictionary,
        "first_available_audio": dictionary,
        "first_available_audio_source": dictionary,
        "all": dictionary + external,
    }
    for mode, records in expected.items():
        session.config["app"]["audio_autochoose_mode"] = mode
        assert (
            session.choose_audio({}, [], [(True, dictionary), (False, external)])
            == records
        )
        assert session.choose_audio({}, external, []) == external
    session.commit(CardStatus.ADD, {"word": "bare", "examples": ["sentence"]})
    session.replace_saved(
        0,
        {
            "word": "edited",
            "examples": ["sentence"],
            "additional": {
                "audio_data": {
                    "audio_src": ["a"],
                    "audio_src_type": ["local"],
                    "audio_saving_paths": ["b"],
                }
            },
        },
    )
    assert session.saved[0][S.ADDITIONAL_DATA][S.AUDIO_DATA][S.AUDIO_SRCS] == ["a"]


def test_saved_browser_clears_tags_and_keeps_custom_data(window, qtbot):
    from src.ui.dialogs import SavedBrowser

    data = window.editor.collect()
    data[S.ADDITIONAL_DATA][S.USER_TAGS] = "old"
    window.session.commit(CardStatus.ADD, data)
    dialog = SavedBrowser(window)
    qtbot.addWidget(dialog)
    dialog.editor.user_tags.clear()
    dialog.reject()
    page = window.session.saved[0]
    assert page[S.ADDITIONAL_DATA][S.USER_TAGS] == ""
    assert page[S.CARD_DATA]["custom"]["keep"]


def test_save_failure_keeps_window_open(window, qtbot, monkeypatch):
    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(window.session, "save", fail)
    window._closing = True
    window.save_files(notify=False)
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert not window._closing
    assert not window._saving
    assert window.isVisible()
    assert "disk full" in window.reported_errors[0]


def test_manual_card_at_end_is_persisted_and_can_be_revisited(window):
    window.navigate(100)
    window.editor.word.setText("manual")
    window.editor.choose_sentence(0)
    window.save_and_refresh()
    assert window.session.deck.get_deck()[-1][1][F.word] == "manual"
    window.navigate(-1)
    assert window.editor.word.text() == "manual"


def test_bad_deck_does_not_replace_session(window, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("broken JSON")
    original = window.session.deck
    import pytest

    with pytest.raises(ValueError):
        window.session.open_deck(path)
    assert window.session.deck is original


def test_navigation_shortcuts_work_while_editing(window, qtbot, qapp):
    window.activateWindow()
    window.editor.word.setFocus()
    qapp.processEvents()
    qtbot.keyClick(
        window.editor.word, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier
    )
    assert window.editor.word.text() == "second"
    window.editor.word.insert(" edited")
    qtbot.keyClick(
        window.editor.word, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier
    )
    assert window.editor.word.text() == "first"


def test_automatic_audio_error_is_visible_and_manual_fetch_retries(window, qtbot):
    from conftest import MemoryConfig
    from src.consts import ParserType
    from src.plugins_loading.wrappers import (
        BatchGeneratorWrapper,
        ExternalDataGenerator,
    )

    calls = []

    def generate(word, card_data):
        calls.append(word)
        if len(calls) == 1:
            return [], "Forvo denied the request (HTTP 403)"
        yield
        return [("https://example.test/recovered.mp3", "recovered")], ""

    plugin = BatchGeneratorWrapper(
        ParserType.web, "forvo", MemoryConfig({}, ""), generate
    )
    window.editor.generators["audio"] = ExternalDataGenerator(plugin)
    window.editor.load_audio(silent=True)
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert "HTTP 403" in window.editor.status.text()
    assert not window.editor.status.isHidden()
    window.editor.load_audio()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert calls == ["first", "first"]
    assert window.editor.audio_model.rowCount() == 1
    assert window.editor.status.isHidden()
