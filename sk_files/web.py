# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""DuckDuckGo search (only with the Web flag on): the JSON instant answers first, the HTML results
page when they have nothing."""

from __future__ import annotations

import html as _html
import re

import requests

API_URL = "https://api.duckduckgo.com/"
HTML_URL = "https://html.duckduckgo.com/html/"
# DuckDuckGo blocks unknown clients: a normal browser User-Agent.
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/124.0.0.0 Safari/537.36"}


def _clean(s: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def search(query: str, max_results: int = 5) -> str:
    query = (query or "").strip()
    if not query:
        return "Error: say what to search for."
    results: list[str] = []
    try:
        r = requests.get(API_URL, params={"q": query, "format": "json", "no_redirect": "1", "no_html": "1"},
                         headers=HEADERS, timeout=10)
        r.raise_for_status()
        data = r.json()
        if data.get("AbstractText"):
            results.append(f"[{data.get('AbstractSource', '')}] {data['AbstractText'].strip()}")
        for t in data.get("RelatedTopics", []):
            if len(results) >= max_results:
                break
            if t.get("Text"):
                results.append(f"- {t['Text'].strip()} ({t.get('FirstURL', '')})")
        if not results:
            r = requests.post(HTML_URL, data={"q": query, "kl": "wt-wt"}, headers=HEADERS, timeout=10)
            r.raise_for_status()
            page = r.text
            titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', page)
            snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', page, re.DOTALL)
            urls = re.findall(r'result__url[^>]*>\s*(.*?)\s*<', page)
            for i in range(min(len(titles), len(snippets), max_results)):
                url = urls[i].strip() if i < len(urls) else ""
                results.append(f"- {_clean(titles[i])}: {_clean(snippets[i])} ({url})")
    except requests.exceptions.ConnectionError:
        return "Error: no internet connection."
    except requests.exceptions.Timeout:
        return "Error: DuckDuckGo took too long to answer."
    except Exception as e:  # noqa: BLE001 - shown to the model as a failed lookup
        return f"Error while searching: {e}"
    if not results:
        return f"No web results for '{query}'."
    return f"Web results for '{query}':\n" + "\n".join(results)
