"""計測スクリプトの後始末のテスト (docker・uv などは偽物に差し替え、複製した scripts/ と仮の HOME で動かす)。"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def sandbox(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """scripts/ の複製と、外部コマンドを偽物にした環境変数を返す。"""
    repo = tmp_path / "repo"
    (repo / "runs").mkdir(parents=True)
    shutil.copytree(REPO / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("local.env"))
    fake = tmp_path / "bin"
    fake.mkdir()
    bodies = {
        "docker": '[ "$1" = inspect ] && exit 1; exit 0',
        # wait は「サーバーが落ちている」を表す 2 を返す
        "uv": f'echo "$*" >>"{tmp_path}/uv.log"; [ "$3" = wait ] && exit 2; exit 0',
        # hf download の代わりに --local-dir にファイルを置く
        "uvx": 'for a; do d="$a"; done; mkdir -p "$d/UD-IQ1_S"; echo new >"$d/UD-IQ1_S/m-00001-of-00001.gguf"',
        "nvidia-smi": "exit 1", "sudo": "exit 1", "ollama": "exit 1", "claude": "exit 1",
    }
    for name, body in bodies.items():
        (fake / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake / name).chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path / "home"), "PATH": f"{fake}:{os.environ['PATH']}"}
    for k in ("KEEP", "SKIP_SPEED", "SKIP_QUALITY", "GPU_TENANT_CONTAINER", "GPU_TENANT_RESTORE"):
        env.pop(k, None)
    return repo, env


def _phase3(repo: Path, env: dict[str, str]) -> None:
    subprocess.run([str(repo / "scripts/phase3.sh"), "glm53-flash"], env=env, check=True, capture_output=True, timeout=60)


def test_phase3_keeps_models_that_existed_before(sandbox: tuple[Path, dict[str, str]]) -> None:
    repo, env = sandbox
    other = Path(env["HOME"]) / "llm-lab/gguf/GLM-5.3-Flash-GGUF/UD-Q4/mine.gguf"
    other.parent.mkdir(parents=True)
    other.write_text("別の量子化")
    _phase3(repo, env)
    assert other.exists()


def test_phase3_removes_its_own_download_and_skips_quality_on_dead_server(
    sandbox: tuple[Path, dict[str, str]],
) -> None:
    repo, env = sandbox
    _phase3(repo, env)
    assert not (Path(env["HOME"]) / "llm-lab/gguf/GLM-5.3-Flash-GGUF").exists()
    # 起動に失敗したサーバーに問題を送って、前回の品質の結果を上書きしない
    assert "llm-bench quality" not in (repo.parent / "uv.log").read_text()


def test_stop_ollama_does_not_kill_reused_pid(sandbox: tuple[Path, dict[str, str]]) -> None:
    repo, env = sandbox
    logs = Path(env["HOME"]) / "llm-lab/logs"
    logs.mkdir(parents=True)
    victim = subprocess.Popen(["sleep", "30"])
    try:
        (logs / "ollama-bench.pid").write_text(f"{victim.pid}\n")
        subprocess.run(["bash", "-c", f'source "{repo}/scripts/lib.sh"; stop_ollama_bench'], env=env, check=True)
        assert victim.poll() is None
        assert not (logs / "ollama-bench.pid").exists()
    finally:
        victim.kill()
        victim.wait()


def test_bench_leaves_startup_time_to_the_run_command(sandbox: tuple[Path, dict[str, str]]) -> None:
    """起動時間を先に書いて前回の値を消さないよう、計測のコマンドに渡す。"""
    repo, env = sandbox
    (repo.parent / "bin/uv").write_text(f'#!/bin/sh\necho "$*" >>"{repo.parent}/uv.log"\n')
    old = repo / "runs/x/startup_seconds.txt"
    old.parent.mkdir()
    old.write_text("99\n")
    subprocess.run(["bash", "-c", f'source "{repo}/scripts/lib.sh"; bench x http://127.0.0.1:1 - --note "a b"'], env=env, check=True)
    assert old.read_text() == "99\n"
    last = (repo.parent / "uv.log").read_text().splitlines()[-1]
    assert "llm-bench run --label x" in last and "--startup-seconds" in last and last.endswith("--note a b")
