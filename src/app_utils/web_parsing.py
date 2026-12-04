"""HTTP page loading shared by the search plugins."""

from bs4 import BeautifulSoup
import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/114.0"
}


def search_page(url, provider, timeout, params=None):
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        status = response.status_code
        if status in (403, 429):
            return (
                None,
                f"[{provider}] Search is unavailable (HTTP {status}). The provider denied or limited this request.",
            )
        response.raise_for_status()
    except requests.RequestException as exc:
        return None, f"[{provider}] Couldn't fetch search page: {exc}"
    soup = BeautifulSoup(response.text, "html.parser")
    title = soup.title.get_text(strip=True).lower() if soup.title else ""
    if soup.select_one(
        '#challenge-form, form[action*="consent.google"], form[action*="/sorry/"]'
    ) or title.startswith(("just a moment", "attention required!")):
        return (
            None,
            f"[{provider}] The provider returned a consent or verification page instead of search results.",
        )
    if soup.select_one('a[href*="/httpservice/retry/enablejs"]'):
        return (
            None,
            f"[{provider}] The provider returned a JavaScript-only page instead of search results.",
        )
    return soup, ""
