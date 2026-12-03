"""Tests for tablero/follow.py. Every progress line here is a real line from the es-reasoning-finetune logs
(results/queue.log, results/phase1_run.log, results/train_control.log, results/causal_run.log)."""
from datetime import datetime

from tablero.follow import Tracker, parse_line

QUEUE = [  # results/queue.log, 2026-11-12, q2 noreason
    "[2026-11-12T17:59:45] (638/750) id=213 en finish=stop prompt=76 completion=278 wall=4.4s draft=231/201",
    "[2026-11-12T17:59:45] (637/750) id=213 es finish=stop prompt=86 completion=299 wall=5.2s draft=267/209",
    "[2026-11-12T17:59:47] (639/750) id=213 zh finish=stop prompt=67 completion=259 wall=4.5s draft=231/182",
    "[2026-11-12T17:59:49] (640/750) id=214 es finish=stop prompt=102 completion=222 wall=4.0s draft=201/154",
    "[2026-11-12T17:59:52] (641/750) id=214 en finish=stop prompt=91 completion=363 wall=6.2s draft=321/258",
]
PHASE1 = [  # results/phase1_run.log, 2026-10-09 (4 workers: out of order)
    "[2026-10-09T17:11:15] (44/600) id=63 es finish=stop prompt=302 completion=1463 wall=26.4s draft=1449/979",
    "[2026-10-09T17:11:30] (46/600) id=66 es finish=stop prompt=310 completion=1784 wall=31.0s draft=1776/1191",
    "[2026-10-09T17:11:35] (48/600) id=70 es finish=stop prompt=297 completion=1153 wall=19.4s draft=1101/785",
    "[2026-10-09T17:11:35] (47/600) id=69 es finish=stop prompt=300 completion=1390 wall=22.1s draft=1242/977",
    "[2026-10-09T17:12:06] (45/600) id=64 es finish=stop prompt=302 completion=3344 wall=70.1s draft=3966/2022",
]
TRAIN = [  # results/train_control.log, 2026-12-01
    "[2026-12-01T19:04:54] step 33/250 loss=0.582 gnorm=0.136 lr=9.74e-05 tokens=17320 sec=21.8",
    "[2026-12-01T19:05:15] step 34/250 loss=0.4661 gnorm=0.1168 lr=9.72e-05 tokens=16546 sec=20.9",
    "[2026-12-01T19:05:33] step 35/250 loss=0.8401 gnorm=0.2035 lr=9.70e-05 tokens=14220 sec=18.1",
    "[2026-12-01T19:05:53] step 36/250 loss=0.679 gnorm=0.1707 lr=9.67e-05 tokens=15126 sec=19.4",
    "[2026-12-01T19:06:10] step 37/250 loss=0.4234 gnorm=0.1424 lr=9.65e-05 tokens=13306 sec=17.3",
]
BNB_WARNING = "MatMul8bitLt: inputs will be cast from torch.float32 to float16 during quantization"


def track(lines, window_s=900):
    t = Tracker(window_s=window_s)
    for line in lines:
        t.feed(parse_line(line))
    return t


def test_parse_item_and_step_lines():
    ev = parse_line(QUEUE[0])
    assert (ev["kind"], ev["done"], ev["total"]) == ("progress", 638, 750)
    assert ev["ts"] == datetime(2026, 11, 12, 17, 59, 45)
    ev = parse_line(TRAIN[0])
    assert (ev["kind"], ev["done"], ev["total"]) == ("progress", 33, 250)


def test_lines_without_timestamp_are_ignored():
    assert parse_line(BNB_WARNING) is None
    assert parse_line("") is None
    assert parse_line("[2026-11-12T17:59:45] run: .venv/bin/python -u scripts/run_baseline.py") is None


def test_out_of_order_workers_keep_the_highest_count():
    t = track(PHASE1)
    assert t.done == 48 and t.total == 600


def test_training_eta_from_real_steps():
    v = track(TRAIN).view()
    # 4 steps in 76 s -> 213 steps left -> about 4047 s (67 min)
    assert 60 * 60 <= v["eta_s"] <= 75 * 60
    assert abs(v["pct"] - 37 / 250) < 1e-9
    assert v["finish"] > datetime(2026, 12, 1, 20, 0)


def test_noise_lines_between_steps_change_nothing():
    noisy = [x for line in TRAIN for x in (line, BNB_WARNING, BNB_WARNING)]
    assert track(noisy).view()["eta_s"] == track(TRAIN).view()["eta_s"]


def test_item_run_start_reads_total_and_stop_at():
    start = ("[2026-11-12T17:40:00] tag=noreason bench=mgsm thinking=False workers=4 port=8092 "
             "langs=['es', 'en', 'zh']; done=0 this run=750 stop_at=18:45")
    ev = parse_line(start)
    assert (ev["kind"], ev["total"]) == ("start", 750)
    assert ev["stop_at"] == datetime(2026, 11, 12, 18, 45)
    v = track([start] + QUEUE).view()
    assert v["stop_at"] == datetime(2026, 11, 12, 18, 45)
    assert v["finish"] < v["stop_at"] and v["pct_at_stop"] is None   # finishes before the cut-off


def test_training_that_will_not_finish_before_stop_at():
    start = "[2026-12-01T19:04:35] arm=control steps=250 start=32 stop_at=19:30"
    v = track([start] + TRAIN).view()
    assert v["stop_at"] == datetime(2026, 12, 1, 19, 30)
    assert v["finish"] > v["stop_at"]
    # 1430 s left at ~0.0526 steps/s -> ~75 more steps -> ~112/250
    assert 0.40 <= v["pct_at_stop"] <= 0.50


def test_stop_at_earlier_than_start_means_next_day():
    ev = parse_line("[2026-12-01T23:30:00] arm=A steps=250 start=0 stop_at=01:00")
    assert ev["stop_at"] == datetime(2026, 12, 2, 1, 0)


def test_resume_ignores_the_time_before_it():
    lines = [
        "[2026-12-01T19:12:30] step 59/250 loss=0.5 gnorm=0.1 lr=9e-05 tokens=15000 sec=19.0",
        "[2026-12-01T19:13:02] step 60/250 loss=0.5 gnorm=0.1 lr=9e-05 tokens=15000 sec=19.0",
        "[2026-12-02T10:00:00] resumed from checkpoints/control/step_60 at step 60/250",
        "[2026-12-02T10:00:20] step 61/250 loss=0.5 gnorm=0.1 lr=9e-05 tokens=15000 sec=20.0",
        "[2026-12-02T10:00:40] step 62/250 loss=0.5 gnorm=0.1 lr=9e-05 tokens=15000 sec=20.0",
    ]
    v = track(lines).view()
    # rate from the resumed run only: 2 steps / 40 s -> 188 left -> 3760 s; the overnight gap does not count
    assert abs(v["eta_s"] - 3760) < 1


def test_window_uses_recent_speed():
    slow = [f"[2026-12-01T10:{m:02d}:00] step {m // 5 + 1}/250 loss=0.5" for m in range(0, 30, 5)]   # 1 step / 5 min
    fast = [f"[2026-12-01T10:30:{s:02d}] step {7 + s // 10}/250 loss=0.5" for s in range(0, 60, 10)]  # 1 step / 10 s
    v = track(slow + fast, window_s=120).view()
    assert v["eta_s"] < 3600        # recent speed (10 s/step) wins; the old speed would give ~20 h


def test_end_lines():
    assert parse_line("[2026-11-13T13:49:07] run finished: 20 written this run; total in file=20/20")["status"] == "done"
    assert parse_line("[2026-11-12T18:45:01] stop_at 18:45 reached; not starting id=300 es or later")["status"] == "stopped"
    assert parse_line("[2026-12-01T19:13:02] --stop-after-step 70 reached")["status"] == "stopped"
    t = track(QUEUE + ["[2026-11-12T18:10:00] run finished: 750 written this run; total in file=750/750"])
    v = t.view()
    assert v["status"] == "done" and v["eta_s"] == 0


def test_no_estimate_before_two_progress_points():
    v = track(TRAIN[:1]).view()
    assert v["eta_s"] is None and v["pct"] == 33 / 250
