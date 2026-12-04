"""Google image search, preserving the get(word) batching protocol."""
import json
import os
from urllib.parse import parse_qs, urlsplit

import requests

from .. import config_management, parsers_return_types
from src.app_utils.image_parsing import batches, image_url, json_payloads, search_page, unique_urls, walk_json

PLUGIN_NAME = os.path.split(os.path.dirname(__file__))[-1]
_CONF_VALIDATION_SCHEME = {"timeout": (1, [int, float], [])}
_CONF_DOCS = """
timeout:
    Request timeout in seconds.
    type: integer or float
    default value: 1
"""
config = config_management.LoadableConfig(config_location=os.path.dirname(__file__),
                                          validation_scheme=_CONF_VALIDATION_SCHEME,
                                          docs=_CONF_DOCS)


def _image_urls(soup):
    originals, thumbnails = [], []
    def add(value):
        url = image_url(value)
        if url:
            host = urlsplit(url).hostname or ""
            target = thumbnails if host.startswith("encrypted-tbn") and host.endswith(".gstatic.com") else originals
            target.append(url)
    for element in soup.select("div.rg_meta"):
        try:
            metadata = json.loads(element.get_text())
        except ValueError:
            continue
        if isinstance(metadata, dict):
            add(metadata.get("ou"))
    for anchor in soup.select('a[href*="imgurl="]'):
        try:
            for url in parse_qs(urlsplit(anchor["href"]).query).get("imgurl", []):
                add(url)
        except ValueError:
            continue
    for payload in json_payloads(soup):
        for value in walk_json(payload):
            if isinstance(value, list) and len(value) >= 3 and all(isinstance(dimension, (int, float)) for dimension in value[1:3]):
                add(value[0])
            elif isinstance(value, dict):
                for key in ("ou", "originalUrl", "imageUrl", "contentUrl", "thumbnailUrl"):
                    add(value.get(key))
    if not originals:
        for image in soup.select("img"):
            add(image.get("data-src") or image.get("src"))
    return unique_urls(originals or thumbnails)


def get(word: str) -> parsers_return_types.IMAGE_SCRAPPER_RETURN_T:
    word = word.strip()
    if not word:
        return [], f"[{PLUGIN_NAME}] Empty image query."
    soup, error = search_page("https://www.google.com/search", PLUGIN_NAME, config["timeout"],
                              params={"tbm": "isch", "q": word})
    if error:
        return [], error
    urls = _image_urls(soup)
    if not urls:
        return [], f"[{PLUGIN_NAME}] No image URLs found. The provider may require JavaScript or have changed its search page."
    return (yield from batches(urls))
