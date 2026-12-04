"""Forvo HTTP and playback parsing without executing page JavaScript."""

import base64
import binascii
import re
from typing import Optional
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from .consts import _HEADERS, _PLUGIN_NAME

_PLAY_MP3 = re.compile(r"\bPlay\s*\(\s*[^,]+,\s*(['\"])(.*?)\1\s*,", re.DOTALL)


def needs_verification(soup):
    title = soup.title.get_text(strip=True).lower() if soup.title else ""
    return bool(
        soup.select_one("#challenge-form, #cf-challenge-running, #challenge-running")
        or title.startswith(("just a moment", "attention required!"))
    )


def get_forvo_page(
    url: str, timeout: int | float = 1
) -> tuple[Optional[BeautifulSoup], str]:
    try:
        response = requests.get(url, headers=_HEADERS, timeout=timeout)
        if response.status_code == 403:
            return (
                None,
                f"[{_PLUGIN_NAME}] Forvo denied the request (HTTP 403). The page is not accessible to the app.",
            )
        if response.status_code == 429:
            return (
                None,
                f"[{_PLUGIN_NAME}] Forvo is rate-limiting requests (HTTP 429). Try again later.",
            )
        if response.status_code == 404:
            return None, f"[{_PLUGIN_NAME}] Word page not found (HTTP 404)."
        response.raise_for_status()
        content = response.content.decode("utf-8")
    except requests.RequestException as exc:
        return None, f"[{_PLUGIN_NAME}] Couldn't get web page: {exc}"
    except UnicodeDecodeError as exc:
        return None, f"[{_PLUGIN_NAME}] Couldn't decode page as UTF-8: {exc}"

    soup = BeautifulSoup(content, "html.parser")
    if needs_verification(soup):
        return (
            None,
            f"[{_PLUGIN_NAME}] Forvo returned a browser verification page instead of pronunciations.",
        )
    return soup, ""


def get_audio_link(onclickFunction: str) -> str:
    """Decode the MP3 argument from a Forvo Play(...) control."""
    match = _PLAY_MP3.search(onclickFunction)
    if match is None:
        raise ValueError("No Forvo Play() MP3 argument found")
    encoded = match.group(2).strip()
    if not encoded:
        raise ValueError("Empty Forvo MP3 argument")
    try:
        decoded = base64.b64decode(
            encoded + "=" * (-len(encoded) % 4), validate=True
        ).decode("utf-8")
    except (binascii.Error, UnicodeError, ValueError) as exc:
        raise ValueError("Invalid Forvo MP3 encoding") from exc
    if (
        not decoded
        or decoded.startswith(("/", "\\"))
        or ":" in decoded
        or any(part == ".." for part in decoded.split("/"))
    ):
        raise ValueError("Invalid Forvo MP3 path")
    return "https://audio00.forvo.com/mp3/" + quote(decoded, safe="/%")


def get_forvo_audio_link(audioLi) -> str:
    """Playback controls may be divs, spans, buttons, or links."""
    controls = ([audioLi] if audioLi.has_attr("onclick") else []) + audioLi.select(
        "[onclick]"
    )
    for control in controls:
        try:
            return get_audio_link(control["onclick"])
        except ValueError:
            continue
    raise ValueError("No valid Forvo playback control found")
