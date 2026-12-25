"""同じラベルで再実行したとき、過去の行を残しつつ集計に混ぜないことのテスト。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from local_llm_bench import cli
from local_llm_bench.metrics import RequestResult


def _write_config(path: Path) -> Path:
    """1シナリオだけの設定ファイルを書く。"""
    cfg = {"api": "openai", "base_url": "http://127.0.0.1:1", "model": "m", "api_key": "", "timeout": 1, "warmup": 0,
           "repeats": 1, "seed": 1, "instruction": "x", "scenarios": [{"name": "s", "prompt_tokens": 20, "max_tokens": 11}]}
    path.write_text(yaml.safe_dump(cfg))
    return path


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


def test_rerun_moves_the_earlier_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """上書きしていた前回のファイルが previous/ に残り、直下と比較表は最新だけになる。"""
    monkeypatch.setattr(cli, "run_request", lambda **kw: RequestResult(kw["scenario"], kw["repeat"], 10, 11, 0.0, 1.0, 2.0))
    monkeypatch.setattr(cli, "gpu_info", lambda: [])
    cfg, out = _write_config(tmp_path / "c.yaml"), tmp_path / "x"
    runs = []
    for i in range(3):
        monkeypatch.setattr(cli.os, "getpid", lambda i=i: i)
        assert cli.main(["run", "--config", str(cfg), "--label", "x", "--out-dir", str(tmp_path), "--note", f"n{i}",
                         "--startup-seconds", str(10 + i)]) == 0
        runs.append(json.loads((out / "summary.json").read_text())["run"])
    assert sorted(p.name for p in (out / "previous").iterdir()) == sorted(runs[:2])
    for i, d in enumerate([out / "previous" / runs[0], out / "previous" / runs[1], out]):
        saved = yaml.safe_load((d / "config.yaml").read_text())
        assert (saved["run"], saved["note"]) == (runs[i], f"n{i}")
        assert json.loads((d / "summary.json").read_text())["run"] == runs[i]
        assert (d / "startup_seconds.txt").read_text() == f"{10 + i}\n"
        assert (d / "monitor.csv").exists()
    assert len((out / "results.jsonl").read_text().splitlines()) == 3  # 追記のファイルは移さない

    md = tmp_path / "c.md"
    assert cli.main(["compare", *map(str, tmp_path.glob("x*")), "--markdown", str(md)]) == 0
    assert [ln.split(" | ")[0] for ln in md.read_text().splitlines()[2:]] == ["| x"]
    assert cli.main(["compare", str(out), *map(str, sorted((out / "previous").iterdir())), "--markdown", str(md)]) == 0
    assert len(md.read_text().splitlines()) == 2 + 3


def test_results_without_run_id_are_kept_by_start_time(tmp_path: Path) -> None:
    """ID を付ける前の版の結果は開始日時で残し、同じ名前があっても上書きしない。"""
    for expected in ("20261018-223054", "20261018-223054-2"):
        (tmp_path / "config.yaml").write_text("label: x\nstarted_at: '2026-10-18T22:30:54.327957'\n")
        assert cli.keep_previous(tmp_path, cli.RUN_FILES) == tmp_path / "previous" / expected
    (tmp_path / "config.yaml").write_text("run: ../../escape\nstarted_at: '2026-10-18T22:30:55'\n")
    assert cli.keep_previous(tmp_path, cli.RUN_FILES) == tmp_path / "previous" / "20261018-223055"
    (tmp_path / "config.yaml").write_text("a: [\n")  # 書きかけで壊れている
    dest = cli.keep_previous(tmp_path, cli.RUN_FILES)
    assert dest is not None and (dest / "config.yaml").read_text() == "a: [\n"


def test_first_run_does_not_create_previous(tmp_path: Path) -> None:
    """起動時間やメモだけがあるフォルダーは、前回の結果とみなさない。"""
    (tmp_path / "startup_seconds.txt").write_text("5\n")
    assert cli.keep_previous(tmp_path, cli.RUN_FILES) is None
    assert [p.name for p in tmp_path.iterdir()] == ["startup_seconds.txt"]


def test_quality_rerun_keeps_the_earlier_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """品質評価の再実行でも前回の回答を残し、同じラベルの速度の結果は動かさない。"""
    qset, out = tmp_path / "q.jsonl", tmp_path / "x"
    qset.write_text(json.dumps({"set": "gsm8k", "id": 0, "prompt": "q", "answer": "1"}) + "\n")
    out.mkdir()
    (out / "summary.json").write_text("{}")
    for answer in ("1", "2"):
        monkeypatch.setattr(cli, "run_request", lambda a=answer, **kw: RequestResult("gsm8k", 0, 1, 1, 0.0, 1.0, 1.0, extra={"content": f"答え: {a}"}))
        assert cli.main(["quality", "--label", "x", "--sets", str(qset), "--out-dir", str(tmp_path)]) == 0
    (previous,) = (out / "previous").iterdir()
    assert sorted(p.name for p in previous.iterdir()) == sorted(cli.QUALITY_FILES)
    assert [json.loads((d / "quality-summary.json").read_text())["gsm8k"]["ok"] for d in (previous, out)] == [1, 0]
    assert (out / "summary.json").exists()
