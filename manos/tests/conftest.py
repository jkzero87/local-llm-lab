"""Keep pytest's temp dirs out of /tmp: the task wrapper mounts a private tmpfs there."""

from pathlib import Path


def pytest_configure(config):
    if not config.option.basetemp:
        config.option.basetemp = str(Path(__file__).resolve().parents[1] / ".pytest-tmp")
