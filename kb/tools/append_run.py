#!/usr/bin/env python3
"""Append validated measured-run rows to kb/data/runs.jsonl.

The row schema is read from the JSON example in kb/README.md, so README stays the single definition.
Keys missing from a row are written as null; unknown keys, wrong types and a `source` file that does not
exist under ~/local-llm-lab are rejected, and nothing is written if any row in the call is invalid.

Usage:
  append_run.py '{"date": "2026-11-30", "model": "...", ...}'   # one row as an argument
  append_run.py - < rows.jsonl                                  # one row per stdin line
  append_run.py --check                                         # validate the existing runs.jsonl
"""
import json, os, re, sys

KB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAB = os.path.dirname(KB)
RUNS = os.path.join(KB, "data", "runs.jsonl")
REQUIRED = ("date", "model", "workload", "source")
NUMBERS = ("prompt_tokens", "prefill_tps", "gen_tps", "generated_tokens", "wall_s", "vram_peak_mib")
BOOLS = ("correct", "survived", "certified")


def schema_keys(readme=os.path.join(KB, "README.md")):
    """Return the ordered key list of the runs.jsonl example in README.md.

    @returns list of key names in the order they appear in the README example
    """
    text = open(readme, encoding="utf-8").read()
    block = re.search(r"### `data/runs\.jsonl` schema.*?```json\n(.*?)```", text, re.S)
    if not block:
        raise SystemExit("README.md has no runs.jsonl schema block")
    return list(json.loads(" ".join(block.group(1).split("\n"))).keys())


def validate(row, keys):
    """Check one row and return it with every schema key present (missing keys become null).

    @param row dict parsed from JSON
    @param keys schema key list from schema_keys()
    @returns the normalized row in schema key order
    @raises ValueError describing every problem found
    """
    if not isinstance(row, dict):
        raise ValueError("row is not a JSON object")
    errs = [f"unknown key {k!r}" for k in row if k not in keys]
    for k in REQUIRED:
        if not isinstance(row.get(k), str) or not row[k].strip():
            errs.append(f"{k!r} is required (non-empty string)")
    if isinstance(row.get("date"), str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["date"]):
        errs.append("date must be YYYY-MM-DD")
    for k in ("quant", "engine", "flags", "drafter"):
        if row.get(k) is not None and not isinstance(row[k], str):
            errs.append(f"{k!r} must be a string or null")
    for k in NUMBERS:
        v = row.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0):
            errs.append(f"{k!r} must be a non-negative number or null")
    for k in BOOLS:
        if row.get(k) is not None and not isinstance(row[k], bool):
            errs.append(f"{k!r} must be true, false or null")
    src = row.get("source")
    if isinstance(src, str) and src.strip() and not os.path.isfile(os.path.join(LAB, src)):
        errs.append(f"source {src!r} is not a file under {LAB}")
    if errs:
        raise ValueError("; ".join(errs))
    return {k: row.get(k) for k in keys}


def append_run(row, path=RUNS):
    """Validate one row and append it as a single JSON line.

    @param row dict with schema keys (see kb/README.md)
    @param path runs.jsonl path, default kb/data/runs.jsonl
    @returns the normalized row that was written
    """
    return append_runs([row], path)[0]


def append_runs(rows, path=RUNS):
    """Validate all rows first, then append them; an invalid row writes nothing.

    @param rows iterable of dicts
    @param path runs.jsonl path
    @returns list of normalized rows written
    """
    keys = schema_keys()
    out = []
    for i, r in enumerate(rows, 1):
        try:
            out.append(validate(r, keys))
        except ValueError as e:
            raise ValueError(f"row {i}: {e}") from None
    with open(path, "a", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return out


def check(path=RUNS):
    """Validate every line of an existing runs.jsonl.

    @param path runs.jsonl path
    @returns number of valid lines; raises ValueError on the first bad line
    """
    keys = schema_keys()
    n = 0
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        try:
            validate(json.loads(line), keys)
        except (ValueError, json.JSONDecodeError) as e:
            raise ValueError(f"{path}:{n}: {e}") from None
    return n


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv == ["--check"]:
        print(f"{check()} valid rows in {RUNS}")
        return 0
    if argv == ["-"]:
        rows = [json.loads(l) for l in sys.stdin if l.strip()]
    elif len(argv) == 1:
        rows = [json.loads(argv[0])]
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        written = append_runs(rows)
    except ValueError as e:
        print(f"rejected, nothing written: {e}", file=sys.stderr)
        return 1
    print(f"appended {len(written)} row(s) to {RUNS}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
