"""失敗した試行を集計に混ぜないことのテスト。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from local_llm_bench import cli
from local_llm_bench.metrics import RequestResult


def test_needle_summary_ignores_errors_and_warmup() -> None:
    recs = [
        {"scenario": "s", "needle_found": True, "prompt_tokens": 10},
        {"scenario": "s", "needle_found": False, "prompt_tokens": None, "error": "HTTP 400"},
        {"scenario": "s", "needle_found": False, "prompt_tokens": 10, "warmup": True},
        {"scenario": "other"},
    ]
    assert cli._needle_summary(recs) == {"s": {"n": 1, "found": 1, "prompt_tokens": [10]}}


def test_quality_excludes_failed_requests_from_accuracy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    items = [{"set": "gsm8k", "id": i, "prompt": "q", "answer": "1"} for i in range(4)]
    qset = tmp_path / "q.jsonl"
    qset.write_text("".join(json.dumps(it) + "\n" for it in items))

    def fake(**kw: object) -> RequestResult:
        """0番は正答、1番は誤答、2・3番は通信エラー。"""
        i = int(kw["repeat"])  # type: ignore[call-overload]
        r = RequestResult("gsm8k", i, 1, 1, 0.0, 1.0, 1.0, extra={"content": f"答え: {i + 1}"})
        if i >= 2:
            r.error = "ConnectError: refused"
        return r

    monkeypatch.setattr(cli, "run_request", fake)
    rc = cli.main(["quality", "--label", "q", "--sets", str(qset), "--out-dir", str(tmp_path)])
    st = json.loads((tmp_path / "q" / "quality-summary.json").read_text())["gsm8k"]
    assert (st["n"], st["ok"], st["errors"], st["no_answer"], st["accuracy"]) == (4, 1, 2, 0, 0.5)
    assert rc == 1
