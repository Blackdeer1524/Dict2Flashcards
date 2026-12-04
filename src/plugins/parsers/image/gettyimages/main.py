"""Getty image search using image URLs actually supplied by the search page."""

import os
from urllib.parse import quote, urlsplit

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


def _image_urls(soup):
    urls = []

    def add(value):
        url = image_url(value)
        if url and urlsplit(url).hostname in (
            "media.gettyimages.com",
            "media.istockphoto.com",
        ):
            urls.append(url)

    for image in soup.select("img, source"):
        # Prefer the largest advertised source; retain its signed query string.
        variants = (image.get("srcset") or image.get("data-srcset") or "").split(",")
        if variants[-1].strip():
            add(variants[-1].strip().split()[0])
        else:
            add(image.get("data-src") or image.get("src"))
    for payload in json_payloads(soup):
        for value in walk_json(payload):
            if isinstance(value, dict):
                for key in ("contentUrl", "thumbnailUrl", "imageUrl", "uri", "src"):
                    add(value.get(key))
            elif isinstance(value, str):
                add(value)
    return unique_urls(urls)


def get(word: str) -> parsers_return_types.IMAGE_SCRAPPER_RETURN_T:
    word = word.strip()
    if not word:
        return [], f"[{PLUGIN_NAME}] Empty image query."
    soup, error = search_page(
        f"https://www.gettyimages.com/photos/{quote(word, safe='')}",
        PLUGIN_NAME,
        config["timeout"],
    )
    if error:
        return [], error
    urls = _image_urls(soup)
    if not urls:
        return (
            [],
            f"[{PLUGIN_NAME}] No image URLs found. The provider may require JavaScript or have changed its search page.",
        )
    return (yield from batches(urls))
