"""Forvo protocol regressions; plugin configs and HTTP are isolated."""

import base64
import importlib
from pathlib import Path
import shutil
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest
import requests

from src.consts import ParserType
from src.plugins_loading.wrappers import BatchGeneratorWrapper, ExternalDataGenerator


@pytest.fixture
def forvo(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[1] / "src/plugins/parsers/audio/web/forvo"
    for name in ("consts.py", "page_processing.py", "main.py"):
        shutil.copyfile(source / name, tmp_path / name)
    name = "src.plugins.parsers.audio.web._forvo_test"
    package = ModuleType(name)
    package.__path__ = [str(tmp_path)]
    monkeypatch.setitem(sys.modules, name, package)
    main = importlib.import_module(name + ".main")
    main.config["browser_fallback"] = False
    processing = importlib.import_module(name + ".page_processing")
    yield SimpleNamespace(main=main, processing=processing)
    for key in list(sys.modules):
        if key.startswith(name + "."):
            sys.modules.pop(key, None)


def play(path):
    encoded = base64.b64encode(path.encode()).decode()
    return f"Play(123, '{encoded}', '', false, '', '', 'h');return false;"


def page(html):
    return BeautifulSoup(html, "html.parser")


def getter(forvo):
    return ExternalDataGenerator(
        BatchGeneratorWrapper(
            ParserType.web, "forvo", forvo.main.config, forvo.main.get
        )
    )


def test_forvo_request_honors_timeout(forvo, monkeypatch):
    request = Mock(return_value=Mock(content=b"<html></html>"))
    monkeypatch.setattr(forvo.processing.requests, "get", request)
    soup, error = forvo.processing.get_forvo_page("https://forvo.com/word/test/", 2.5)
    assert soup is not None
    assert not error
    assert request.call_args.kwargs["timeout"] == 2.5


def test_forvo_playback_controls_are_language_scoped_and_paginated(forvo, monkeypatch):
    html = f'''<div id="language-container-en"><ul class="pronunciations-list">
      <li><div class="layout"></div><span onclick="{play("first.mp3")}"></span>
        <span class="info">Pronunciation by <b>Alice</b></span><span class="from">United Kingdom</span></li>
      <li><button onclick="{play("second.mp3")}"></button><span class="info">Bob</span></li>
      </ul></div>
      <div id="language-container-de"><ul><li class="en_other"><div onclick="{play("wrong.mp3")}"></div></li></ul></div>'''
    request = Mock(return_value=(page(html), ""))
    monkeypatch.setattr(forvo.main, "get_forvo_page", request)
    generator = getter(forvo)
    first = generator.get(1, word="test", card_data={})
    assert first[0].result == [
        (
            "https://audio00.forvo.com/mp3/first.mp3",
            "Pronunciation by Alice\nUnited Kingdom",
        )
    ]
    second = generator.get(1, word="test", card_data={})
    assert second[0].result == [("https://audio00.forvo.com/mp3/second.mp3", "Bob")]
    remainder = generator.get(1, word="test", card_data={})
    if remainder is not None:
        assert not any(result.result for result in remainder)
        assert generator.get(1, word="test", card_data={}) is None
    assert request.call_count == 1
    assert (
        getter(forvo).get(5, word="test", card_data={})[0].result
        == first[0].result + second[0].result
    )
    assert request.call_count == 1


def test_forvo_skips_malformed_recording_and_keeps_valid_ones(forvo, monkeypatch):
    html = f'''<div id="language-container-en"><ul>
      <li class="en_1"><div onclick="Play(1,'not base64','','');"></div></li>
      <li class="en_2"><div onclick="{play("valid.mp3")}"></div></li>
      </ul></div>'''
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (page(html), "")
    )
    result = getter(forvo).get(5, word="test", card_data={})[0]
    assert result.result == [("https://audio00.forvo.com/mp3/valid.mp3", "")]
    assert "1" in result.error_message


def test_forvo_encodes_word_as_one_path_segment(forvo, monkeypatch):
    request = Mock(
        return_value=(page('<div id="language-container-en"><ul></ul></div>'), "")
    )
    monkeypatch.setattr(forvo.main, "get_forvo_page", request)
    getter(forvo).get(1, word="  test / café?#  ", card_data={})
    assert (
        request.call_args.args[0]
        == "https://forvo.com/word/test%20%2F%20caf%C3%A9%3F%23/"
    )


def test_forvo_empty_query_does_not_make_request(forvo, monkeypatch):
    request = Mock(return_value=(page(""), ""))
    monkeypatch.setattr(forvo.main, "get_forvo_page", request)
    result = getter(forvo).get(1, word="  ", card_data={})[0]
    assert not result.result
    assert result.error_message
    request.assert_not_called()


@pytest.mark.parametrize("status", [403, 404, 429])
def test_forvo_http_errors_are_reported_without_tracebacks(forvo, monkeypatch, status):
    response = Mock(status_code=status)
    monkeypatch.setattr(forvo.processing.requests, "get", Mock(return_value=response))
    soup, error = forvo.processing.get_forvo_page("https://forvo.com/word/test/")
    assert soup is None
    assert f"HTTP {status}" in error


def test_forvo_timeout_is_returned_as_plugin_error(forvo, monkeypatch):
    monkeypatch.setattr(
        forvo.processing.requests,
        "get",
        Mock(side_effect=requests.Timeout("timed out")),
    )
    soup, error = forvo.processing.get_forvo_page("https://forvo.com/word/test/", 0.1)
    assert soup is None
    assert "timed out" in error


def test_forvo_verification_page_is_not_reported_as_missing_word(forvo, monkeypatch):
    response = Mock(
        status_code=200,
        content=b'<html><title>Just a moment...</title><form id="challenge-form"></form></html>',
    )
    monkeypatch.setattr(forvo.processing.requests, "get", Mock(return_value=response))
    soup, error = forvo.processing.get_forvo_page("https://forvo.com/word/test/")
    assert soup is None
    assert "verification" in error


@pytest.mark.parametrize("quote_char", ["'", '"'])
def test_forvo_mp3_decoder_accepts_quotes_spacing_and_missing_padding(
    forvo, quote_char
):
    encoded = base64.b64encode(b"folder/audio.mp3").decode().rstrip("=")
    onclick = f"return Play ( 123 , {quote_char}{encoded}{quote_char} , 'ogg', false );"
    assert (
        forvo.processing.get_audio_link(onclick)
        == "https://audio00.forvo.com/mp3/folder/audio.mp3"
    )


@pytest.mark.parametrize(
    "onclick", ["toggle()", "Play(1,'','','');", "Play(1,'***','','');"]
)
def test_forvo_invalid_playback_is_a_parse_error(forvo, onclick):
    with pytest.raises(ValueError):
        forvo.processing.get_audio_link(onclick)


def test_forvo_cache_is_language_specific_and_deduplicates(forvo, monkeypatch):
    html = f'''<div id="language-container-en"><ul class="pronunciations-list">
        <li><div onclick="{play("en.mp3")}"></div></li>
        <li><span onclick="{play("en.mp3")}"></span></li></ul></div>
        <div id="language-container-de"><ul>
        <li><div onclick="{play("de.mp3")}"></div></li></ul></div>'''
    request = Mock(return_value=(page(html), ""))
    monkeypatch.setattr(forvo.main, "get_forvo_page", request)
    assert getter(forvo).get(5, word="test", card_data={})[0].result == [
        ("https://audio00.forvo.com/mp3/en.mp3", "")
    ]
    forvo.main.config["language_code"] = "de"
    assert getter(forvo).get(5, word="test", card_data={})[0].result == [
        ("https://audio00.forvo.com/mp3/de.mp3", "")
    ]
    forvo.main.config["language_code"] = "en"
    assert getter(forvo).get(5, word="test", card_data={})[0].result == [
        ("https://audio00.forvo.com/mp3/en.mp3", "")
    ]
    assert request.call_count == 2


@pytest.mark.parametrize(
    "html",
    [
        "<html></html>",
        '<div id="language-container-en"><ul></ul></div>',
        "<div id=\"language-container-en\"><ul><li><span onclick=\"Play(1,'bad','',false);\"></span></li></ul></div>",
    ],
)
def test_forvo_missing_or_unparseable_recordings_return_error(forvo, monkeypatch, html):
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (page(html), "")
    )
    result = getter(forvo).get(5, word="test", card_data={})[0]
    assert not result.result
    assert result.error_message


def test_forvo_failed_request_is_not_cached(forvo, monkeypatch):
    html = f'<div id="language-container-en"><ul><li><div onclick="{play("valid.mp3")}"></div></li></ul></div>'
    request = Mock(side_effect=[(None, "HTTP 403"), (page(html), "")])
    monkeypatch.setattr(forvo.main, "get_forvo_page", request)
    assert (
        getter(forvo).get(1, word="test", card_data={})[0].error_message == "HTTP 403"
    )
    assert getter(forvo).get(1, word="test", card_data={})[0].result == [
        ("https://audio00.forvo.com/mp3/valid.mp3", "")
    ]
    assert request.call_count == 2


@pytest.mark.parametrize("tag", ["div", "span", "button", "a", "li"])
def test_forvo_playback_control_can_use_different_elements(forvo, monkeypatch, tag):
    control = f'<{tag} onclick="{play("valid.mp3")}"></{tag}>'
    recording = control if tag == "li" else f"<li>{control}</li>"
    html = f'<div id="language-container-en"><ul>{recording}</ul></div>'
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (page(html), "")
    )
    result = getter(forvo).get(1, word="test", card_data={})[0]
    assert result.result == [("https://audio00.forvo.com/mp3/valid.mp3", "")]
    assert not result.error_message


def browser_fallback(forvo, monkeypatch, response):
    browser = ModuleType(forvo.main.__package__ + ".browser")
    browser.rendered_pronunciations = Mock(return_value=response)
    monkeypatch.setitem(sys.modules, browser.__name__, browser)
    forvo.main.config["browser_fallback"] = True
    return browser.rendered_pronunciations


def test_forvo_browser_fallback_returns_recordings_and_keeps_batch_protocol(
    forvo, monkeypatch
):
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (None, "HTTP 403")
    )
    records = [
        ("https://audio00.forvo.com/mp3/first.mp3", "Alice"),
        ("https://audio00.forvo.com/mp3/second.mp3", "Bob"),
    ]
    render = browser_fallback(forvo, monkeypatch, (records, ""))
    generator = getter(forvo)
    assert generator.get(1, word="test", card_data={})[0].result == records[:1]
    assert generator.get(2, word="test", card_data={})[0].result == records[1:]
    render.assert_called_once_with("test", "en", forvo.main.config["browser_timeout"])
    assert getter(forvo).get(5, word="test", card_data={})[0].result == records
    render.assert_called_once()


@pytest.mark.parametrize("status", [404, 429])
def test_forvo_missing_words_and_rate_limits_do_not_open_browser(
    forvo, monkeypatch, status
):
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (None, f"HTTP {status}")
    )
    render = browser_fallback(forvo, monkeypatch, ([], ""))
    assert (
        f"HTTP {status}"
        in getter(forvo).get(1, word="test", card_data={})[0].error_message
    )
    render.assert_not_called()


def test_forvo_browser_failure_can_be_retried(forvo, monkeypatch):
    monkeypatch.setattr(
        forvo.main, "get_forvo_page", lambda *args, **kwargs: (None, "HTTP 403")
    )
    render = browser_fallback(forvo, monkeypatch, ([], "Verification timed out"))
    assert (
        "Verification timed out"
        in getter(forvo).get(1, word="test", card_data={})[0].error_message
    )
    render.return_value = ([("https://audio00.forvo.com/mp3/retry.mp3", "speaker")], "")
    assert getter(forvo).get(1, word="test", card_data={})[0].result
    assert render.call_count == 2


def test_forvo_javascript_page_uses_browser_fallback(forvo, monkeypatch):
    monkeypatch.setattr(
        forvo.main,
        "get_forvo_page",
        lambda *args, **kwargs: (page("<html></html>"), ""),
    )
    records = [("https://audio00.forvo.com/mp3/rendered.mp3", "speaker")]
    render = browser_fallback(forvo, monkeypatch, (records, ""))
    assert getter(forvo).get(1, word="test", card_data={})[0].result == records
    render.assert_called_once()
