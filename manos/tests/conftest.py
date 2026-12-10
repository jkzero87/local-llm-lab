"""Keep pytest's temp dirs out of /tmp: the task wrapper mounts a private tmpfs there."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    if not config.option.basetemp:
        config.option.basetemp = str(Path(__file__).resolve().parents[1] / ".pytest-tmp")


@pytest.fixture(autouse=True)
def journal_default_to_tmp(tmp_path, monkeypatch):
    """No test may touch the real ~/local-llm-lab/notes/manos-log.md."""
    import tasks
    monkeypatch.setattr(tasks, "JOURNAL_DEFAULT", tmp_path / "manos-log-default.md")
