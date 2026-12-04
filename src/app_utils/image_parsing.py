"""Shared, UI-free helpers for the bundled image-search plugins."""

import json
import re
from urllib.parse import urlsplit

from .web_parsing import HEADERS, search_page


def image_url(value):
    if not isinstance(value, str):
        return None
    if value.startswith("//"):
        value = "https:" + value
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    return value if parts.scheme in ("http", "https") and parts.hostname else None


def unique_urls(values):
    return list(dict.fromkeys(url for value in values if (url := image_url(value))))


def json_payloads(soup):
    """Decode JSON data without relying on fixed nesting positions or running JS."""
    decoder = json.JSONDecoder()
    for script in soup.find_all("script"):
        text = script.get_text().strip()
        if not text:
            continue
        try:
            yield json.loads(text)
            continue
        except ValueError:
            pass
        if "AF_initDataCallback" in text:
            for match in re.finditer(r"\bdata\s*:\s*", text):
                try:
                    value, _ = decoder.raw_decode(text[match.end() :])
                except ValueError:
                    continue
                yield value


def walk_json(value):
    # Iterative traversal avoids recursion failures on deeply nested provider data.
    pending = [value]
    while pending:
        current = pending.pop()
        yield current
        if isinstance(current, dict):
            pending.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            pending.extend(reversed(current))


def batches(urls):
    size = yield
    position = 0
    while position < len(urls):
        if not isinstance(size, int) or size <= 0:
            raise ValueError("Image batch size must be a positive integer")
        batch = urls[position : position + size]
        position += len(batch)
        if position == len(urls):
            return batch, ""
        size = yield batch, ""
    return [], ""
