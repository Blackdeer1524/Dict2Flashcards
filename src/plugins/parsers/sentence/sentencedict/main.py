"""SentenceDict examples using the existing get(word, card_data) protocol."""

import os
from urllib.parse import quote

import requests

from .. import config_management, parsers_return_types
from src.app_utils.sentence_parsing import (
    clean_sentences,
    numbered_sentence_text,
    sentence_batches,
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
        f"https://sentencedict.com/{quote(word, safe='')}.html",
        FILE_PATH,
        config["timeout"],
    )
    if error:
        return [], error
    block = soup.find("div", id="all")
    if block is None:
        return (
            [],
            f"[{FILE_PATH}] Couldn't find the sentence examples on the search page.",
        )
    sentences = clean_sentences(
        numbered_sentence_text(row) for row in block.find_all("div", recursive=False)
    )
    if not sentences:
        return [], f"[{FILE_PATH}] No sentence examples found."
    return (yield from sentence_batches(sentences))
