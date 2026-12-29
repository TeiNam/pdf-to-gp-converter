"""프로바이더 — 어느 쪽이든 같은 질문에 같은 방식으로 답을 받는가. 네트워크는 쓰지 않는다."""

import base64
import types

import pytest

from tab_pdf import ai, websearch

PNG = b"\x89PNG fake"
_real_search = websearch.search      # conftest 가 막기 전의 것


def _config(backend, **extra):
    return ai.Config(backend=backend, model="m", api_key="k", region="r", **extra)


class _Stream:
    def __init__(self, message):
        self._message = message

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def get_final_message(self):
        return self._message


def _text(value):
    return types.SimpleNamespace(type="text", text=value)


def _fake_anthropic(monkeypatch, replies):
    """`replies` 를 차례로 돌려준다. 예외면 던진다. 보낸 요청을 모아 준다."""
    sent = []

    def stream(**kwargs):
        sent.append(kwargs)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return _Stream(reply)
    monkeypatch.setattr(ai, "_anthropic_client", lambda *_: types.SimpleNamespace(
        messages=types.SimpleNamespace(stream=stream)))
    return sent


def _fake_openai(monkeypatch, content='{"a": 1}', finish="stop"):
    sent = []

    def create(**kwargs):
        sent.append(kwargs)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(
            finish_reason=finish, message=types.SimpleNamespace(content=content))])
    monkeypatch.setattr(ai, "_openai_client", lambda *_: types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create))))
    return sent


def _fake_bedrock(monkeypatch, text='{"a": 1}', stop="end_turn"):
    sent = []

    def converse(**kwargs):
        sent.append(kwargs)
        return {"stopReason": stop, "output": {"message": {"content": [{"text": text}]}}}
    monkeypatch.setattr(ai, "_bedrock_client", lambda *_: types.SimpleNamespace(converse=converse))
    return sent


def test_every_provider_sends_the_same_picture(monkeypatch):
    claude = _fake_anthropic(monkeypatch, [types.SimpleNamespace(
        content=[types.SimpleNamespace(type="thinking"), _text('{"a": 1}')], stop_reason="end_turn")])
    gpt, bedrock = _fake_openai(monkeypatch), _fake_bedrock(monkeypatch)
    for backend in ai.BACKENDS:
        assert ai.ask_json(_config(backend), "시스템", "질문", (PNG,)) == {"a": 1}
    encoded = base64.b64encode(PNG).decode()
    assert claude[0]["messages"][0]["content"][0]["source"]["data"] == encoded
    assert gpt[0]["messages"][1]["content"][0]["image_url"]["url"].endswith(encoded)
    assert bedrock[0]["messages"][0]["content"][0]["image"]["source"]["bytes"] == PNG


@pytest.mark.parametrize("backend", ai.BACKENDS)
def test_truncated_answers_name_the_setting_to_raise(backend, monkeypatch):
    _fake_anthropic(monkeypatch, [types.SimpleNamespace(
        content=[_text('{"a":')], stop_reason="max_tokens")])
    _fake_openai(monkeypatch, '{"a":', "length")
    _fake_bedrock(monkeypatch, '{"a":', "max_tokens")
    with pytest.raises(ai.AiUnavailable, match="AI_MAX_TOKENS"):
        ai.ask_json(_config(backend), "s", "u")


def test_refused_options_are_not_sent_again(monkeypatch):
    """Opus 5.6 은 추론 끄기와 temperature 를 거부한다 — 요청마다 되풀이하지 않는다."""
    import anthropic

    def refused(message):
        error = anthropic.BadRequestError.__new__(anthropic.BadRequestError)
        Exception.__init__(error, message)
        return error
    done = types.SimpleNamespace(content=[_text("{}")], stop_reason="end_turn")
    sent = _fake_anthropic(monkeypatch, [
        refused("thinking: disabled is not supported"), refused("temperature is deprecated"),
        done, done])
    config = _config(ai.BACKEND_ANTHROPIC)
    ai.ask_json(config, "s", "u")
    ai.ask_json(config, "s", "u")
    assert ["thinking" in s or "temperature" in s for s in sent] == [True, True, False, False]


def test_claude_search_continues_a_paused_turn(monkeypatch):
    paused = types.SimpleNamespace(content=[_text("찾는 중")], stop_reason="pause_turn")
    done = types.SimpleNamespace(content=[_text('{"bpm": [74]}')], stop_reason="end_turn")
    sent = _fake_anthropic(monkeypatch, [paused, done])
    assert ai.ask_web_json(_config(ai.BACKEND_ANTHROPIC), "s", "u", "q") == {"bpm": [74]}
    assert sent[0]["tools"][0]["name"] == "web_search"
    assert sent[1]["messages"][1] == {"role": "assistant", "content": paused.content}


def test_providers_without_search_read_our_results(monkeypatch):
    sent = _fake_bedrock(monkeypatch)
    monkeypatch.setattr(websearch, "search", lambda query: f"{query} 결과")
    assert ai.ask_web_json(_config(ai.BACKEND_BEDROCK), "s", "질문", "검색어") == {"a": 1}
    assert "검색어 결과" in sent[0]["messages"][0]["content"][0]["text"]


def test_no_search_result_is_an_error_not_a_guess(monkeypatch):
    sent = _fake_bedrock(monkeypatch)
    with pytest.raises(ai.AiUnavailable, match="검색"):
        ai.ask_web_json(_config(ai.BACKEND_BEDROCK), "s", "u", "q")
    assert not sent, "검색 결과 없이 모델의 기억을 물으면 안 된다"


def test_load_config_detects_anthropic():
    config = ai.load_config({"AI_MODEL": "claude-opus-5-6", "ANTHROPIC_API_KEY": "secret-key"})
    assert config.backend == ai.BACKEND_ANTHROPIC and "secret" not in config.label


def test_blocked_search_site_is_not_hammered(monkeypatch):
    calls = []

    class Blocked:
        status = 202

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    monkeypatch.setattr(websearch, "_BLOCKED", set())
    monkeypatch.setattr(websearch.urllib.request, "urlopen",
                        lambda *_, **__: calls.append(1) or Blocked())
    assert _real_search("a") is None and _real_search("b") is None
    assert len(calls) == 1
