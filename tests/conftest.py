"""테스트가 실제 AI·웹을 부르지 않게 막는다. AI 는 이제 기본으로 켜져 있다."""

import pytest

from tab_pdf import ai, websearch

_AI_VARIABLES = ("AI_BACKEND", "AI_MODEL", "OPENAI_MODEL", "OPENAI_API_KEY", "OPENAI_BASE_URL",
                 "ANTHROPIC_API_KEY", "AWS_BEARER_TOKEN_BEDROCK", "BEDROCK_PROFILES")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for name in _AI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ai, "_load_dotenv", lambda: None)
    monkeypatch.setattr(websearch, "search", lambda _: None)
    ai._UNSUPPORTED.clear()
