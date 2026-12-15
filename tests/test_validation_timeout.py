"""A validation that exceeds ``validation_timeout_s`` ends as a null, labelled result."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import ollab.kgen.validate_owl as validate_owl
from ollab.kgen.metrics import _consistency_flags
from ollab.kgen.run import load_config
from ollab.kgen.validate_owl import ConsistencyReport, check_consistency
from tests.support import MINI, ROOT

NS = "http://example.org/mini#"
TURTLE = f"@prefix : <{NS}> .\n:one a :Pizza .\n"

# Stands in for a validation that never ends: it starts a grandchild (as
# HermiT's Java process would be) and then blocks.
_BLOCKING = """
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
open(sys.argv[1], "w").write(str(child.pid))
time.sleep(600)
"""


def _alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_blocking_validation_is_stopped_with_its_children(tmp_path: Path, monkeypatch) -> None:
    pidfile = tmp_path / "grandchild.pid"
    real_popen = subprocess.Popen

    def fake_popen(command, *args, **kwargs):
        if command[1:3] == ["-m", "ollab.kgen._validate_worker"]:
            command = [sys.executable, "-c", _BLOCKING, str(pidfile)]
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(validate_owl.subprocess, "Popen", fake_popen)
    started = time.perf_counter()
    report = check_consistency(MINI, TURTLE, timeout_s=3)
    assert time.perf_counter() - started < 30
    assert report.consistent is None
    assert report.error == "validation_timeout"
    assert report.unsatisfiable_classes == ()
    grandchild = int(pidfile.read_text())
    for _ in range(50):
        if not _alive(grandchild):
            break
        time.sleep(0.1)
    assert not _alive(grandchild)


def test_child_path_gives_the_same_report_as_in_process() -> None:
    inline = check_consistency(MINI, TURTLE)
    child = check_consistency(MINI, TURTLE, timeout_s=120)
    assert child == inline
    assert child.consistent is True


def test_recursion_error_while_reading_classes_is_a_failed_run(monkeypatch) -> None:
    def explode(_world):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(validate_owl, "_unsatisfiable_classes", explode)
    report = check_consistency(MINI, TURTLE)
    assert report.consistent is None
    assert report.error is not None and report.error.startswith("RecursionError")


def test_expired_unit_has_null_flags() -> None:
    expired = ConsistencyReport(
        consistent=None, unsatisfiable_classes=(), error="validation_timeout"
    )
    baseline = ConsistencyReport(consistent=True, unsatisfiable_classes=(), error=None)
    assert _consistency_flags(expired, baseline) == (None, None, None)


def test_config_field_is_optional_and_positive(tmp_path: Path) -> None:
    main = load_config(ROOT / "configs" / "kgen_main.yaml")
    assert main.validation_timeout_s == 600
    other = load_config(ROOT / "configs" / "kgen_smoke.yaml")
    assert other.validation_timeout_s is None
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        (ROOT / "configs" / "kgen_main.yaml")
        .read_text(encoding="utf-8")
        .replace("validation_timeout_s: 600", "validation_timeout_s: 0"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_config(bad)
