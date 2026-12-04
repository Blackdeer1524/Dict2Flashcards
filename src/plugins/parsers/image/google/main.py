"""Google image search, preserving the get(word) batching protocol."""

import json
import os
import re
from urllib.parse import parse_qs, urlsplit

import requests

from .. import config_management, parsers_return_types
from src.app_utils.image_parsing import (
    batches,
    image_url,
    json_payloads,
    search_page,
    unique_urls,
    walk_json,
)

PLUGIN_NAME = os.path.split(os.path.dirname(__file__))[-1]
_CONF_VALIDATION_SCHEME = {"timeout": (1, [int, float], [])}
_CONF_VALIDATION_SCHEME.update(
    {
        "browser_fallback": (True, [bool], []),
        "browser_timeout": (120, [int, float], []),
    }
)
_CONF_DOCS = """
timeout:
    Request timeout in seconds.
    type: integer or float
    default value: 1

browser_fallback:
    Use the bundled Qt browser when Google requires JavaScript or verification.
    default value: true

browser_timeout:
    Maximum seconds for browser search, including manual Google verification.
    default value: 120
"""
config = config_management.LoadableConfig(
    config_location=os.path.dirname(__file__),
    validation_scheme=_CONF_VALIDATION_SCHEME,
    docs=_CONF_DOCS,
)


def _google_thumbnail(url):
    host = urlsplit(url).hostname or ""
    return host.startswith("encrypted-tbn") and host.endswith(".gstatic.com")


_JS_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2})|([\s\S]))")
_IMAGE_ARRAY = re.compile(r'\[\s*"(?:https?://|//)')


def _embedded_image_urls(soup):
    """Google also nests image tuples inside escaped JavaScript/HTML strings."""

    def unescape(match):
        if match[1] or match[2]:
            return chr(int(match[1] or match[2], 16))
        return {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "\n": ""}.get(
            match[3], match[3]
        )

    decoder = json.JSONDecoder()
    for script in soup.find_all("script"):
        text = script.get_text()
        if "https" not in text and "http" not in text:
            continue
        for _ in range(3):
            for match in _IMAGE_ARRAY.finditer(text):
                try:
                    value, _ = decoder.raw_decode(text, match.start())
                except ValueError:
                    continue
                if (
                    isinstance(value, list)
                    and len(value) >= 3
                    and all(
                        isinstance(size, (int, float)) and size >= 64
                        for size in value[1:3]
                    )
                ):
                    yield value[0]
            decoded = _JS_ESCAPE.sub(unescape, text)
            if decoded == text:
                break
            text = decoded


def _image_urls(soup):
    originals, thumbnails = [], []
    results = soup.select_one("#search, #islrg, #rso") or soup

    def add(value):
        url = image_url(value)
        if url:
            parts = urlsplit(url)
            host = parts.hostname or ""
            if host in (
                "www.gstatic.com",
                "ssl.gstatic.com",
                "www.google.com",
            ) and parts.path.startswith(("/images/branding/", "/logos/", "/favicon")):
                return
            target = thumbnails if _google_thumbnail(url) else originals
            target.append(url)

    for element in soup.select("div.rg_meta"):
        try:
            metadata = json.loads(element.get_text())
        except ValueError:
            continue
        if isinstance(metadata, dict):
            add(metadata.get("ou"))
    for anchor in results.select('a[href*="imgurl="]'):
        try:
            for url in parse_qs(urlsplit(anchor["href"]).query).get("imgurl", []):
                add(url)
        except ValueError:
            continue
    for element in results.select("[data-ou], [data-iurl]"):
        add(element.get("data-ou") or element.get("data-iurl"))
    for payload in json_payloads(soup):
        for value in walk_json(payload):
            if (
                isinstance(value, list)
                and len(value) >= 3
                and all(isinstance(dimension, (int, float)) for dimension in value[1:3])
            ):
                add(value[0])
            elif isinstance(value, dict):
                for key in (
                    "ou",
                    "originalUrl",
                    "imageUrl",
                    "contentUrl",
                    "thumbnailUrl",
                ):
                    add(value.get(key))
    for url in _embedded_image_urls(soup):
        add(url)
    if not originals:
        for image in results.select("img"):
            if (image.get("alt") or "").strip().lower() == "google":
                continue
            add(image.get("data-src") or image.get("src"))
    return unique_urls(originals or thumbnails)


def get(word: str) -> parsers_return_types.IMAGE_SCRAPPER_RETURN_T:
    word = word.strip()
    if not word:
        return [], f"[{PLUGIN_NAME}] Empty image query."
    soup, error = search_page(
        "https://www.google.com/search",
        PLUGIN_NAME,
        config["timeout"],
        params={"tbm": "isch", "q": word},
    )
    urls = _image_urls(soup) if soup is not None else []
    if (
        (not urls or all(_google_thumbnail(url) for url in urls))
        and config["browser_fallback"]
        and "HTTP 429" not in error
    ):
        from .browser import rendered_images

        rendered, browser_error = rendered_images(word, config["browser_timeout"])
        if rendered:
            urls, error = rendered, ""
        elif not urls:
            error = browser_error
    if error:
        return [], error
    if not urls:
        return (
            [],
            f"[{PLUGIN_NAME}] No image URLs found. The provider may require JavaScript or have changed its search page.",
        )
    return (yield from batches(urls))
