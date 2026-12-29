"""키 없이도 되는 웹 검색. 모델에 내장된 검색이 없을 때만 쓴다."""

import html
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search?"
DUCKDUCKGO_URL = "https://lite.duckduckgo.com/lite/?"
USER_AGENT = "Mozilla/5.0 (compatible; pdf-to-gp-converter)"
TIMEOUT = 15
# 모델에게 넘길 결과 길이 — 검색 결과 한 쪽이면 충분하다
MAX_LENGTH = 12000

logger = logging.getLogger(__name__)
# DuckDuckGo 는 몇 번 만에 자동 접속을 막는다. 막히면 이 실행에서는 다시 두드리지 않는다
_BLOCKED: set[str] = set()
_HIDDEN = re.compile(r"(?s)<(script|style)\b.*?</\1>")
_TAG = re.compile(r"<[^>]+>")


def search(query: str) -> str | None:
    """검색 결과를 글로 돌려준다. 못 찾으면 None."""
    key = os.environ.get("BRAVE_API_KEY", "").strip()
    if not key and DUCKDUCKGO_URL in _BLOCKED:
        return None
    try:
        return (_brave(query, key) if key else _duckduckgo(query)) or None
    except (OSError, ValueError) as exc:       # 네트워크·HTTP 오류와 깨진 JSON
        logger.warning("웹 검색 실패 (%s): %s", query, exc)
        return None


def _get(url: str, headers: dict[str, str]) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        if response.status != 200:             # DuckDuckGo 는 자동 접속을 202 로 막는다
            _BLOCKED.add(DUCKDUCKGO_URL)
            raise urllib.error.URLError(
                f"검색 사이트가 접속을 막았다 (HTTP {response.status}) — BRAVE_API_KEY 를 쓰면 된다")
        return response.read().decode("utf-8", "replace")


def _brave(query: str, key: str) -> str:
    body = json.loads(_get(
        BRAVE_URL + urllib.parse.urlencode({"q": query, "count": 10, "extra_snippets": "true"}),
        {"X-Subscription-Token": key, "Accept": "application/json"}))
    return "\n\n".join(
        _plain(" ".join([item.get("title", ""), item.get("url", ""), item.get("description", ""),
                         *item.get("extra_snippets", ())]))
        for item in body.get("web", {}).get("results", ()))[:MAX_LENGTH]


def _duckduckgo(query: str) -> str:
    return _plain(_get(DUCKDUCKGO_URL + urllib.parse.urlencode({"q": query}), {}))[:MAX_LENGTH]


def _plain(markup: str) -> str:
    return " ".join(html.unescape(_TAG.sub(" ", _HIDDEN.sub("", markup))).split())
