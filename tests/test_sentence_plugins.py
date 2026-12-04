"""Sentence-plugin protocol, extraction, and editor integration checks."""

import importlib
from pathlib import Path
import shutil
import sys
from types import ModuleType
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt

from src.app_utils.decks import SavedDataDeck as S
from src.consts import ParserType, TypedParserName
from src.plugins_loading.chaining import ChainOfGenerators
from src.plugins_loading.wrappers import BatchGeneratorWrapper, ExternalDataGenerator


@pytest.fixture
def sentence_plugin(tmp_path, monkeypatch):
    modules = []

    def load(provider):
        target = tmp_path / provider
        target.mkdir()
        source = (
            Path(__file__).resolve().parents[1]
            / "src/plugins/parsers/sentence"
            / provider
            / "main.py"
        )
        shutil.copyfile(source, target / "main.py")
        name = f"src.plugins.parsers.sentence._sentence_{provider}_test"
        package = ModuleType(name)
        package.__path__ = [str(target)]
        monkeypatch.setitem(sys.modules, name, package)
        modules.append(name)
        return importlib.import_module(name + ".main")

    yield load
    for name in modules:
        sys.modules.pop(name + ".main", None)


def wrapped(plugin):
    return ExternalDataGenerator(
        BatchGeneratorWrapper(
            ParserType.web, plugin.FILE_PATH, plugin.config, plugin.get
        )
    )


def response(html, status=200):
    return Mock(
        text=html,
        content=html.encode(),
        status_code=status,
        url="https://example.test/search",
    )


def html_for(provider, sentences):
    if provider == "sentencedict":
        return (
            '<div id="all">'
            + "".join(
                f"<div>{i + 1} {sentence}</div>" for i, sentence in enumerate(sentences)
            )
            + "</div>"
        )
    return (
        "<ul>"
        + "".join(
            f'<li class="sentence-row"><span>{sentence}</span></li>'
            for sentence in sentences
        )
        + "</ul>"
    )


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_sentence_batches_can_change_size_without_skipping_or_repeating(
    sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    sentences = [
        "One.",
        "Two words.",
        "Three words here.",
        "Four words live here.",
        "Five words are written here.",
    ]
    request = Mock(return_value=response(html_for(provider, sentences)))
    monkeypatch.setattr(plugin.requests, "get", request)
    generator = wrapped(plugin)
    arguments = {"word": "test", "card_data": {"word": "test"}}
    assert generator.get(2, **arguments)[0].result == sentences[:2]
    assert generator.get(1, **arguments)[0].result == sentences[2:3]
    assert generator.get(3, **arguments)[0].result == sentences[3:]
    remainder = generator.get(3, **arguments)
    if remainder is not None:
        assert not any(result.result for result in remainder)
        assert generator.get(3, **arguments) is None
    assert request.call_count == 1


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_sentence_cleanup_deduplicates_whitespace_and_preserves_inline_punctuation(
    sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    html = html_for(
        provider,
        [
            "A <em>test</em><!-- hidden -->, indeed.",
            "  A test, indeed.  ",
            "  More\n than&nbsp;one.  ",
        ],
    )
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(10, word="test", card_data={})[0]
    assert result.result == ["More than one.", "A test, indeed."]
    assert not result.error_message


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_empty_sentence_query_does_not_make_request(
    sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    request = Mock(return_value=response(""))
    monkeypatch.setattr(plugin.requests, "get", request)
    result = wrapped(plugin).get(2, word="  ", card_data={})[0]
    assert not result.result
    assert result.error_message
    request.assert_not_called()


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_empty_or_changed_sentence_page_returns_error(
    sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    monkeypatch.setattr(
        plugin.requests, "get", Mock(return_value=response("<html></html>"))
    )
    result = wrapped(plugin).get(2, word="test", card_data={})[0]
    assert not result.result
    assert result.error_message


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
@pytest.mark.parametrize("status", [403, 429])
def test_sentence_http_error_is_reported(
    sentence_plugin, monkeypatch, provider, status
):
    plugin = sentence_plugin(provider)
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response("", status)))
    result = wrapped(plugin).get(2, word="test", card_data={})[0]
    assert not result.result
    assert f"HTTP {status}" in result.error_message


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_sentence_network_failure_is_reported(sentence_plugin, monkeypatch, provider):
    import requests

    plugin = sentence_plugin(provider)
    monkeypatch.setattr(
        plugin.requests,
        "get",
        Mock(side_effect=requests.ConnectionError("Cannot resolve host")),
    )
    result = wrapped(plugin).get(2, word="test", card_data={})[0]
    assert not result.result
    assert "Cannot resolve host" in result.error_message


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_sentence_query_encoding_and_timeout(sentence_plugin, monkeypatch, provider):
    plugin = sentence_plugin(provider)
    plugin.config["timeout"] = 2.5
    request = Mock(return_value=response(""))
    monkeypatch.setattr(plugin.requests, "get", request)
    wrapped(plugin).get(2, word="  ice cream/?  ", card_data={})
    url = request.call_args.args[0]
    assert "ice%20cream%2F%3F" in url
    assert request.call_args.kwargs["timeout"] == 2.5


def test_sentencedict_numbering_inline_markup_and_watermark(
    sentence_plugin, monkeypatch
):
    plugin = sentence_plugin("sentencedict")
    html = """<div id="all"><div>(1) A <em>test</em>, indeed.</div>
      <div>[2] 1984 was a year.</div><div>3. First<br>line.</div>
      <div>4) This is a test[sentencedict.com/test.html].</div></div>"""
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(10, word="test", card_data={})[0]
    assert set(result.result) == {
        "A test, indeed.",
        "1984 was a year.",
        "First line.",
        "This is a test.",
    }


def test_sentencedict_does_not_duplicate_nested_divs(sentence_plugin, monkeypatch):
    plugin = sentence_plugin("sentencedict")
    html = '<div id="all"><div>1 A <div>test</div> example.</div><div>2 Another example.</div></div>'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    result = wrapped(plugin).get(10, word="test", card_data={})[0]
    assert set(result.result) == {"A test example.", "Another example."}


def test_searchsentences_uses_sentence_text_and_preserves_leading_year(
    sentence_plugin, monkeypatch
):
    plugin = sentence_plugin("searchsentences")
    html = '<li class="sentence-row"><span class="number">1</span><span class="sentence-text">2024 was a year.</span></li>'
    monkeypatch.setattr(plugin.requests, "get", Mock(return_value=response(html)))
    assert wrapped(plugin).get(1, word="test", card_data={})[0].result == [
        "2024 was a year."
    ]


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_sentence_plugin_through_qt_pagination_selection_and_save(
    window, qtbot, sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    sentences = ["One.", "Two words.", "Three words here.", "Four words live here."]
    request = Mock(return_value=response(html_for(provider, sentences)))
    monkeypatch.setattr(plugin.requests, "get", request)
    window.session.generators["sentence"] = wrapped(plugin)
    window.plugins.web_sent_parsers.loaded = [provider]
    window.editor.update_parsers()
    window.config["extern_sentence_placer"]["n_sentences_per_batch"] = 2
    window.editor.load_sentences()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert [text.toPlainText() for _, text in window.editor.sentences[2:]] == sentences[
        :2
    ]
    window.editor.choose_sentence(2)
    assert window.editor.sentences[2][1].isReadOnly()
    window.config["extern_sentence_placer"]["n_sentences_per_batch"] = 1
    window.editor.load_sentences()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert window.editor.sentences[4][1].toPlainText() == sentences[2]
    window.editor.choose_sentence(4)
    window.save_and_refresh()
    qtbot.waitUntil(lambda: not window._commit_pending)
    assert window.session.saved[0][S.CARD_DATA]["examples"] == [
        sentences[0],
        sentences[2],
    ]
    assert request.call_count == 1
    assert not window.reported_errors


def test_sentence_plugin_chain_preserves_card_data_and_batch_changes(
    tmp_path, sentence_plugin, monkeypatch
):
    first, second = sentence_plugin("sentencedict"), sentence_plugin("searchsentences")
    sentences = ["One.", "Two words.", "Three words here."]

    def request(url, **kwargs):
        provider = "sentencedict" if "sentencedict.com" in url else "searchsentences"
        return response(html_for(provider, sentences))

    monkeypatch.setattr(first.requests, "get", request)
    plugins = {
        name: BatchGeneratorWrapper(ParserType.web, name, plugin.config, plugin.get)
        for name, plugin in [("sentencedict", first), ("searchsentences", second)]
    }
    data = {
        "sentences": {
            "chain": [TypedParserName(ParserType.web, name) for name in plugins],
            "config_name": "chain.json",
        }
    }
    chain = ExternalDataGenerator(
        ChainOfGenerators(
            "sentences", data, str(tmp_path), lambda info, _: plugins[info.name]
        )
    )
    arguments = {"word": "test", "card_data": {"word": "test", "custom": "keep"}}
    collected = []
    for size in (2, 1, 2, 1):
        result = chain.get(size, **arguments)
        collected.extend(sentence for group in result for sentence in group.result)
    assert collected == sentences * 2
    assert chain.get(1, **arguments) is None


@pytest.mark.parametrize("provider", ["sentencedict", "searchsentences"])
def test_failed_sentence_fetch_can_be_retried(
    window, qtbot, sentence_plugin, monkeypatch, provider
):
    plugin = sentence_plugin(provider)
    request = Mock(
        side_effect=[
            response("", 403),
            response(html_for(provider, ["Recovered sentence."])),
        ]
    )
    monkeypatch.setattr(plugin.requests, "get", request)
    errors = []
    window.editor.failed.disconnect()
    window.editor.failed.connect(errors.append)
    window.session.generators["sentence"] = wrapped(plugin)
    window.editor.update_parsers()
    window.editor.load_sentences()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert "HTTP 403" in window.editor.status.text()
    assert errors
    window.editor.load_sentences()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    assert window.editor.sentences[-1][1].toPlainText() == "Recovered sentence."
    assert window.editor.status.isHidden()
    assert request.call_count == 2


def test_llm_prompt_returns_one_prompt_and_rebuilds_for_another_definition(
    sentence_plugin, monkeypatch
):
    plugin = sentence_plugin("llm_prompt")
    plugin.config["sentence_count"] = 3
    # Prompt preparation must work without contacting any provider.
    request = Mock(side_effect=AssertionError("Unexpected HTTP request"))
    monkeypatch.setattr("requests.get", request)
    generator = wrapped(plugin)
    definition = "the land along the edge of a river"
    data = {"word": "bank", "definition": definition}
    result = generator.get(10, word=" bank ", card_data=data)[0]
    assert not result.error_message and len(result.result) == 1
    prompt = result.result[0]
    assert 'Target word: "bank"' in prompt
    assert f"Definition: {definition}" in prompt
    assert "Write 3 natural example sentences" in prompt
    assert generator.get(1, word=" bank ", card_data=data) is None
    new_definition = "a financial institution"
    replacement = generator.get(
        1, word="bank", card_data={"definition": new_definition}
    )[0].result[0]
    assert new_definition in replacement and definition not in replacement
    assert data == {"word": "bank", "definition": definition}
    request.assert_not_called()


@pytest.mark.parametrize(
    "word,definition", [("", "a meaning"), ("bank", ""), ("bank", "  ")]
)
def test_llm_prompt_requires_a_word_and_specific_definition(
    sentence_plugin, word, definition
):
    result = wrapped(sentence_plugin("llm_prompt")).get(
        1, word=word, card_data={"definition": definition}
    )[0]
    assert not result.result and result.error_message


def test_llm_prompt_uses_edited_definition_in_sentence_panel(
    window, qtbot, sentence_plugin
):
    plugin = sentence_plugin("llm_prompt")
    window.session.generators["sentence"] = wrapped(plugin)
    window.editor.update_parsers()
    window.editor.definition.setPlainText("the land along the edge of a river")
    window.editor.sentence_query.setText("bank")
    window.editor.load_sentences()
    qtbot.waitUntil(lambda: not window.jobs.busy)
    prompt = window.editor.sentences[-1][1].toPlainText()
    assert 'Target word: "bank"' in prompt
    assert "Definition: the land along the edge of a river" in prompt
    window.editor.choose_sentence(len(window.editor.sentences) - 1)
    assert window.editor.collect(auto_audio=False)["examples"] == [prompt]
    assert not window.reported_errors
