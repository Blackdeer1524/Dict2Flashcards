"""Google Images rendering with the shared interactive Qt browser."""

from urllib.parse import urlencode

from src.app_utils.browser_search import browser_main, run_browser

_RESULT_PREFIX = "DICT2FLASHCARDS_GOOGLE_RESULTS="


def page_state(url, soup, urls):
    """Classify the current page; background CAPTCHA frames are not challenges."""
    from urllib.parse import urlsplit

    location = urlsplit(url)
    title = soup.title.get_text(strip=True).lower() if soup.title else ""
    if location.hostname == "accounts.google.com" or title.startswith(
        "sign in to continue"
    ):
        return "signin"
    if location.path.startswith("/sorry/") or soup.select_one(
        "#challenge-form, form#captcha-form"
    ):
        return "verification"
    if location.hostname == "consent.google.com" or soup.select_one(
        'form[action*="consent.google"]'
    ):
        return "consent"
    return "results" if urls else "loading"


def rendered_images(word, timeout):
    urls, error = run_browser(
        __name__, "google", "google_images", word, timeout, _RESULT_PREFIX, "urls"
    )
    if not all(isinstance(url, str) for url in urls):
        return [], "[google] Browser returned invalid image URLs."
    return urls, error


def main():
    from .main import _google_thumbnail, _image_urls

    def inspect(url, soup, arguments):
        urls = _image_urls(soup)
        return page_state(url, soup, urls), urls, ""

    return browser_main(
        "Google Images",
        "google_images",
        lambda args: (
            "https://www.google.com/search?"
            + urlencode({"q": args.query, "udm": "2", "hl": "en"})
        ),
        inspect,
        _RESULT_PREFIX,
        "urls",
        ready=lambda urls, elapsed: (
            any(not _google_thumbnail(url) for url in urls) or elapsed >= 10000
        ),
        show_loading=False,
    )


if __name__ == "__main__":
    raise SystemExit(main())
