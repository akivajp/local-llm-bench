"""ストリームの行の区切りと、途中のエラーのテスト。"""

from __future__ import annotations

import json

import httpx
import pytest

from local_llm_bench.client import run_request
from local_llm_bench.metrics import RequestResult


def _request(monkeypatch: pytest.MonkeyPatch, body: str) -> RequestResult:
    """固定の SSE を返すサーバーに1リクエスト送った結果を返す。"""
    transport = httpx.MockTransport(lambda req: httpx.Response(200, content=body.encode()))
    orig = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: orig(**{**kw, "transport": transport}))
    return run_request(api="openai", base_url="http://x", model="m", prompt="p", max_tokens=9,
                       scenario="s", repeat=0, keep_content=True)


def test_unicode_line_separators_do_not_split_sse(monkeypatch: pytest.MonkeyPatch) -> None:
    # U+2028 / U+0085 は JSON の文字列にそのまま入れてよい文字で、SSE の改行ではない
    text = "a\u2028b\u0085c"
    chunk = json.dumps({"choices": [{"delta": {"content": text}}]}, ensure_ascii=False)
    r = _request(monkeypatch, f"data: {chunk}\r\n\r\ndata: [DONE]\r\n\r\n")
    assert r.error is None
    assert r.extra["content"] == text


def test_openai_error_in_stream_is_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    # HTTP 200 で始まったストリームの途中のエラーを、成功した試行として集計しない
    r = _request(
        monkeypatch,
        'data: {"choices":[{"delta":{"content":"a"}}]}\n\ndata: {"error":{"code":500,"message":"oom"}}\n\n',
    )
    assert r.error is not None and "oom" in r.error
