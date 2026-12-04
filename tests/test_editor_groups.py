"""Source grouping must preserve media selection and card changes."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox

from src.app_utils.decks import SavedDataDeck as S


def test_sentence_source_titles_follow_batches_and_reset_with_card(window):
    editor = window.editor
    editor.add_sentence("First external sentence.", "[web] sentencedict: first")
    editor.add_sentence("Second external sentence.", "[web] sentencedict: first")
    editor.add_sentence("Another provider.", "[web] searchsentences: first")
    titles = [
        group.title() for group in editor.sentence_container.findChildren(QGroupBox)
    ]
    assert titles == ["[web] sentencedict: first", "[web] searchsentences: first"]
    editor.choose_sentence(2)
    editor.choose_sentence(4)
    assert editor.collect(auto_audio=False)["examples"] == [
        "First external sentence.",
        "Another provider.",
    ]
    editor.set_data("[custom]", {"word": "next", "examples": ["Next card."]})
    assert [text.toPlainText() for _, text in editor.sentences] == ["Next card.", ""]
    assert (
        editor.sentence_layout.count() == 2
    )  # Current card's rows and bottom stretch.


def test_audio_source_titles_preserve_checks_preview_and_deduplication(window):
    editor = window.editor
    first = ("web", "https://example.test/one.mp3", "/tmp/one.mp3")
    second = ("web", "https://example.test/two.mp3", "/tmp/two.mp3")
    editor._add_audio_group(
        "[web] dict! cambridge: first", [first], ["first"], False, True
    )
    editor._add_audio_group(
        "[web] forvo: first", [second], ["Pronunciation by speaker"], False, False
    )
    editor._add_audio_group("[web] forvo: first", [second], ["Duplicate"], False, False)
    assert [editor.audio_model.item(i).text() for i in range(2)] == [
        "[web] dict! cambridge: first",
        "[web] forvo: first",
    ]
    items = list(editor.audio_items())
    assert [item.text() for item in items] == ["first", "Pronunciation by speaker"]
    items[1].setCheckState(Qt.CheckState.Checked)
    saved = editor.collect(auto_audio=False)[S.ADDITIONAL_DATA][S.AUDIO_DATA]
    assert saved[S.AUDIO_SRCS] == [second[1]]
    previews = []
    editor.previewRequested.disconnect()
    editor.previewRequested.connect(previews.append)
    editor.preview_audio(editor.audio_model.item(1).index())
    assert previews == []  # Section titles cannot be played.
    editor.preview_audio(items[1].index())
    assert tuple(previews[0]) == second
    editor.set_data("[custom]", {"word": "next"})
    assert list(editor.audio_items()) == []


def test_sentence_height_grows_and_shrinks_with_edited_text(window, qtbot):
    editor = window.editor
    editor.add_sentence("Short sentence.")
    text = editor.sentences[-1][1]
    qtbot.waitUntil(lambda: text.isVisible() and text.height() < 60)
    assert text.verticalScrollBar().maximum() == 0
    compact_height = text.height()
    text.setPlainText("\n".join(f"Sentence line {i}." for i in range(12)))
    qtbot.waitUntil(lambda: text.height() >= text.fontMetrics().lineSpacing() * 12)
    text.moveCursor(text.textCursor().MoveOperation.End)
    assert text.cursorRect().bottom() < text.viewport().height()
    assert text.verticalScrollBar().maximum() == 0
    text.setPlainText("")
    qtbot.waitUntil(lambda: text.height() == compact_height)


@pytest.mark.parametrize("saved", [False, True])
def test_sentence_height_tracks_wrapping_and_font_size(window, qtbot, saved):
    from src.ui.editor import CardEditor

    editor = CardEditor(window.session, window.jobs, window.lang, saved=saved)
    qtbot.addWidget(editor)
    editor.resize(800, 900)
    editor.set_data(
        "[custom]",
        {"word": "test", "examples": ["A sentence with several words. " * 24]},
    )
    editor.show()
    text = editor.sentences[0][1]
    qtbot.waitUntil(lambda: text.isVisible() and text.width() > 600)
    wide_height = text.height()
    editor.resize(400, 900)
    qtbot.waitUntil(lambda: text.height() > wide_height)
    narrow_height = text.height()
    font = text.font()
    font.setPointSize(font.pointSize() + 6)
    text.setFont(font)
    qtbot.waitUntil(lambda: text.height() > narrow_height)
    larger_font_height = text.height()
    editor.resize(800, 900)
    qtbot.waitUntil(lambda: text.width() > 600 and text.height() < larger_font_height)
    text.moveCursor(text.textCursor().MoveOperation.End)
    assert text.cursorRect().bottom() < text.viewport().height()
    assert text.verticalScrollBar().maximum() == 0
