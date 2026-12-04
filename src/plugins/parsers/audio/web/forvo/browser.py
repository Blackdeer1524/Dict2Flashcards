"""Forvo pronunciation collection with a persistent, interactive Qt browser."""

from urllib.parse import quote, urlsplit

from src.app_utils.browser_search import browser_main, run_browser
from .page_processing import needs_verification

_RESULT_PREFIX = "DICT2FLASHCARDS_FORVO_RESULTS="


def rendered_pronunciations(word, language, timeout):
    records, error = run_browser(
        __name__,
        "forvo",
        "forvo",
        word,
        timeout,
        _RESULT_PREFIX,
        "records",
        ("--language", language),
    )
    if not all(
        isinstance(record, (list, tuple))
        and len(record) == 2
        and all(isinstance(value, str) for value in record)
        for record in records
    ):
        return [], "[forvo] Browser returned invalid pronunciation records."
    return [tuple(record) for record in records], error


def inspect_page(url, soup, arguments):
    from .main import _pronunciations

    title = soup.title.get_text(strip=True).lower() if soup.title else ""
    if needs_verification(soup):
        return "verification", [], ""
    if urlsplit(url).path.startswith("/login"):
        return "signin", [], ""
    records, error = _pronunciations(soup, arguments.language)
    if records:
        return "results", records, error
    if soup.select_one('[id^="language-container-"]') or (soup.h1 and "forvo" in title):
        return "error", [], error
    if title.startswith(
        ("access denied", "error", "page not found")
    ) or soup.select_one("#cf-error-details"):
        return (
            "error",
            [],
            "[forvo] Forvo denied the browser request or the word page is unavailable.",
        )
    return "loading", [], ""


def main():
    return browser_main(
        "Forvo",
        "forvo",
        lambda args: (
            f"https://forvo.com/word/{quote(args.query, safe='')}/#{quote(args.language, safe='')}"
        ),
        inspect_page,
        _RESULT_PREFIX,
        "records",
        show_loading=False,
    )


if __name__ == "__main__":
    raise SystemExit(main())
