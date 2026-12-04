"""Forvo pronunciation plugin, retaining the get(word, card_data) protocol.

Original implementation credits: https://github.com/Rascalov/Anki-Simple-Forvo-Audio
"""

import re
from urllib.parse import quote

from .. import config_management, parsers_return_types
from .consts import _PLUGIN_LOCATION, _PLUGIN_NAME
from .page_processing import get_forvo_audio_link, get_forvo_page

_CONFIG_DOCS = """
language_code
    Audio language to fetch (for example en, de, or ru).
    type: string

timeout
    Request timeout in seconds.
    default value: 1

browser_fallback
    Open the bundled Qt browser when Forvo requires verification or JavaScript.
    default value: true

browser_timeout
    Maximum seconds for browser search, including manual verification.
    default value: 120
"""

_VALIDATION_SCHEME = {
    "language_code": ("en", [str], []),
    "timeout": (1, [int, float], []),
    "browser_fallback": (True, [bool], []),
    "browser_timeout": (120, [int, float], []),
}

config = config_management.LoadableConfig(
    config_location=_PLUGIN_LOCATION,
    validation_scheme=_VALIDATION_SCHEME,
    docs=_CONFIG_DOCS,
)

# Cache parsed recordings, not mutable HTML nodes or generator positions.
CACHED_RESULT = {}
REMOVE_SPACES_PATTERN = re.compile(r"\s+")


def remove_spaces(string: str) -> str:
    return REMOVE_SPACES_PATTERN.sub(" ", string.strip())


def _pronunciations(soup, language):
    section = soup.find(id=f"language-container-{language}")
    if section is None:
        return (
            [],
            f"[{_PLUGIN_NAME}] No pronunciation section for language '{language}'.",
        )
    lists = section.select("ul.pronunciations-list")
    if not lists:
        first_list = section.find("ul")
        lists = [first_list] if first_list is not None else []
    records, seen, malformed = [], set(), 0
    for listing in lists:
        for item in listing.find_all("li"):
            # Ignore voting, navigation, and unrelated list entries.
            controls = ([item] if item.has_attr("onclick") else []) + item.select(
                "[onclick]"
            )
            if not any(
                re.search(r"\bPlay\s*\(", control.get("onclick", ""))
                for control in controls
            ):
                continue
            try:
                url = get_forvo_audio_link(item)
            except ValueError:
                malformed += 1
                continue
            if url in seen:
                continue
            seen.add(url)
            info = []
            for selector in (".info", ".from"):
                element = item.select_one(selector)
                text = (
                    remove_spaces(element.get_text(" ", strip=True))
                    if element is not None
                    else ""
                )
                if text and not any(text in existing for existing in info):
                    info.append(text)
            records.append((url, "\n".join(info)))
    error = (
        f"[{_PLUGIN_NAME}] Skipped {malformed} malformed pronunciation(s)."
        if malformed
        else ""
    )
    if not records and not error:
        error = f"[{_PLUGIN_NAME}] No playable pronunciations found for language '{language}'."
    return records, error


def get(word: str, card_data: dict) -> parsers_return_types.AUDIO_SCRAPPER_RETURN_T:
    word = remove_spaces(word)
    if not word:
        return [], f"[{_PLUGIN_NAME}] Empty pronunciation query."
    language = config["language_code"].strip()
    key = (word, language)
    cached = CACHED_RESULT.get(key)
    if cached is None:
        soup, error = get_forvo_page(
            f"https://forvo.com/word/{quote(word, safe='')}/", timeout=config["timeout"]
        )
        records = []
        if soup is not None and not error:
            records, error = _pronunciations(soup, language)
        if (
            not records
            and config["browser_fallback"]
            and not any(status in error for status in ("HTTP 404", "HTTP 429"))
        ):
            from .browser import rendered_pronunciations

            records, error = rendered_pronunciations(
                word, language, config["browser_timeout"]
            )
        if not records:
            return [], error or f"[{_PLUGIN_NAME}] No pronunciation page returned."
        cached = (tuple(records), error)
        CACHED_RESULT[key] = cached
    records, error = cached
    batch_size = yield
    position = 0
    while position < len(records):
        if not isinstance(batch_size, int) or batch_size <= 0:
            raise ValueError("Forvo batch size must be a positive integer")
        batch = list(records[position : position + batch_size])
        position += len(batch)
        if position == len(records):
            return batch, error
        batch_size = yield batch, error
        error = ""
    return [], error
