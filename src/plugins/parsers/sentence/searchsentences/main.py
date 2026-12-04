"""SearchSentences examples using the existing get(word, card_data) protocol."""

import os
from urllib.parse import quote

import requests

from .. import config_management, parsers_return_types
from src.app_utils.sentence_parsing import (
    clean_sentences,
    sentence_batches,
    sentence_text,
)
from src.app_utils.web_parsing import search_page

FILE_PATH = os.path.split(os.path.dirname(__file__))[-1]
_CONF_VALIDATION_SCHEME = {"timeout": (1, [int, float], [])}
_CONF_DOCS = """
timeout:
    Request timeout in seconds.
    type: integer or float
    default value: 1
"""
config = config_management.LoadableConfig(
    config_location=os.path.dirname(__file__),
    validation_scheme=_CONF_VALIDATION_SCHEME,
    docs=_CONF_DOCS,
)


def get(word: str, card_data: dict) -> parsers_return_types.SENTENCE_SCRAPPER_RETURN_T:
    word = word.strip()
    if not word:
        return [], f"[{FILE_PATH}] Empty sentence query."
    soup, error = search_page(
        f"https://searchsentences.com/words/{quote(word, safe='')}-in-a-sentence",
        FILE_PATH,
        config["timeout"],
    )
    if error:
        return [], error
    texts = []
    for row in soup.select("li.sentence-row"):
        sentence = row.select_one(".sentence-text, .sentence, [itemprop='text']")
        if sentence is None:
            sentence = next(
                (
                    span
                    for span in row.find_all("span")
                    if not {"number", "sentence-number"}.intersection(
                        span.get("class", [])
                    )
                    and span.get("aria-hidden") != "true"
                    and sentence_text(span)
                ),
                row,
            )
        texts.append(sentence_text(sentence))
    sentences = clean_sentences(texts)
    if not sentences:
        return (
            [],
            f"[{FILE_PATH}] No sentence examples found; the page may be empty or its layout may have changed.",
        )
    return (yield from sentence_batches(sentences))
