"""Pre-registered 2026-11-30 tests for task_B. Input is the flat dict the prompt describes.
created/resolutiondate may come back as datetime or as the ISO string (the prompt does not fix the output type);
comments may come back as dicts or objects with author/body."""
import dataclasses
from datetime import datetime, timedelta, timezone
from solution import parse_issue

def dt(x):
    return x if isinstance(x, datetime) else datetime.fromisoformat(x)

def field(c, name):
    return c[name] if isinstance(c, dict) else getattr(c, name)

BASE = {"key": "HADOOP-101", "summary": "NPE on startup", "status": "Resolved",
        "created": "2024-01-02T03:04:05+00:00", "resolutiondate": "2024-01-05T03:04:05+00:00",
        "comments": [{"author": "alice", "body": "Repro attached"}]}

def test_normal_issue():
    i = parse_issue(dict(BASE))
    assert dataclasses.is_dataclass(i)
    assert (i.key, i.summary, i.status) == ("HADOOP-101", "NPE on startup", "Resolved")
    assert dt(i.created) == datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    assert dt(i.resolutiondate) == datetime(2024, 1, 5, 3, 4, 5, tzinfo=timezone.utc)

def test_missing_resolutiondate():
    d = dict(BASE); del d["resolutiondate"]
    assert parse_issue(d).resolutiondate is None

def test_empty_comments():
    assert list(parse_issue(dict(BASE, comments=[])).comments) == []

def test_timezone_in_dates():
    i = parse_issue(dict(BASE, created="2024-03-10T12:00:00+05:30"))
    assert dt(i.created).utcoffset() == timedelta(hours=5, minutes=30)

def test_extra_fields_ignored():
    i = parse_issue(dict(BASE, priority="High", labels=["x"], customfield_10010=7))
    assert i.key == "HADOOP-101"

def test_comments_count():
    cs = [{"author": a, "body": f"b{n}"} for n, a in enumerate(["alice", "bob", "carol"])]
    i = parse_issue(dict(BASE, comments=cs))
    assert len(i.comments) == 3 and [field(c, "author") for c in i.comments] == ["alice", "bob", "carol"]
