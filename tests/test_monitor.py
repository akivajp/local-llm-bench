"""GPU の値が取れない環境での監視のテスト。"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from local_llm_bench import monitor


def test_monitor_without_nvidia_smi_keeps_host_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(*a: object, **kw: object) -> None:
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(monitor.subprocess, "run", missing)
    m = monitor.ResourceMonitor()
    m.samples = [monitor._sample(0.0), monitor._sample(1.0)]
    assert m.peaks()["host_used_peak_gib"] > 0


def test_monitor_tolerates_partial_gpu_samples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 使用率が [N/A] の GPU と、1回だけ nvidia-smi が失敗した場合
    out = argparse.Namespace(stdout="100, 50\n200, [N/A]\n")
    monkeypatch.setattr(monitor.subprocess, "run", lambda *a, **kw: out)
    good = monitor._sample(1.0)
    assert good.gpu_mem_mib == [100, 200] and good.gpu_util == [50, 0]
    bad = monitor.Sample(t=0.0, gpu_mem_mib=[], gpu_util=[], host_used_gib=1.0)
    m = monitor.ResourceMonitor(csv_path=tmp_path / "m.csv", samples=[bad, good])
    assert m.peaks()["gpu1_mem_peak_mib"] == 200
    m.stop()
    lines = (tmp_path / "m.csv").read_text().splitlines()
    assert len({ln.count(",") for ln in lines}) == 1
