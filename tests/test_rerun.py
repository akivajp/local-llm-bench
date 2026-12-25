"""同じラベルで再実行したとき、過去の行を残しつつ集計に混ぜないことのテスト。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from local_llm_bench import cli
from local_llm_bench.metrics import RequestResult


def test_rerun_keeps_old_rows_but_summarizes_only_the_latest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    span = 1.0

    def fake(**kw: object) -> RequestResult:
        """decode の秒数を span にした応答を返す。"""
        return RequestResult(str(kw["scenario"]), int(kw["repeat"]), 10, 11, 0.0, 1.0, 1.0 + span)  # type: ignore[call-overload]

    monkeypatch.setattr(cli, "run_request", fake)
    monkeypatch.setattr(cli, "gpu_info", lambda: [])
    cfg = {"api": "openai", "base_url": "http://127.0.0.1:1", "model": "m", "api_key": "", "timeout": 1, "warmup": 1,
           "repeats": 2, "seed": 1, "instruction": "x", "scenarios": [{"name": "s", "prompt_tokens": 20, "max_tokens": 11}]}
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(cfg))
    out = tmp_path / "x"
    out.mkdir()
    (out / "results.jsonl").write_text('{"scenario": "s", "repeat": 0}\n')  # ID を付ける前の版の行
    runs = []
    for i, span in enumerate((1.0, 2.0)):
        monkeypatch.setattr(cli.os, "getpid", lambda i=i: i)  # 実際には別のプロセスで動く
        assert cli.main(["run", "--config", str(tmp_path / "c.yaml"), "--label", "x", "--out-dir", str(tmp_path)]) == 0
        runs.append(json.loads((out / "summary.json").read_text())["run"])

    summary = json.loads((out / "summary.json").read_text())
    assert summary["scenarios"][0]["n_ok"] == 2
    assert summary["scenarios"][0]["decode_tps_median"] == 5.0  # 2回目の値だけ
    assert yaml.safe_load((out / "config.yaml").read_text())["run"] == runs[1]
    rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    assert [r.get("run") for r in rows] == [None] + [runs[0]] * 3 + [runs[1]] * 3
    assert runs[0] != runs[1]
