#!/usr/bin/env python3
"""Lint final answers against the published writing standards R1-R5.

Every metric is labeled with its source; docs/answer-reference.md holds the
sources, the thresholds and the meaning of each column.

A session's FINAL ANSWER is its last assistant message; every other assistant
message counts as text shown between tool calls (R5). Code blocks, inline code,
table rows and URLs are stripped before the prose metrics are computed.

Usage:
  answer_lint.py --label validacion --ids b54e6c08,session-1234...
  answer_lint.py --label before --preset standard-light-qwen4 \
      --created-from 2026-12-08T00:00:00-05:00 \
      --created-to 2026-12-10T16:30:00-05:00 --newest 10

Rows are written to scratch/answer-lint/<label>.csv and printed as a table.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "manos"))
import sessions  # noqa: E402  (manos/sessions.py)

# --------------------------------------------------------------------------
# text extraction / stripping
# --------------------------------------------------------------------------

WORD_RE = re.compile(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9'_-]*")
VOWELS = "aeiouáéíóúü"


def strip_for_prose(text: str) -> str:
    """Strip code blocks, inline code, table rows and URLs; keep prose+headings."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"~~~.*?~~~", " ", text, flags=re.S)
    text = re.sub(r"```.*$", " ", text, flags=re.S)   # unclosed fence
    text = re.sub(r"~~~.*$", " ", text, flags=re.S)
    text = re.sub(r"`[^`\n]+`", " ", text)
    lines = [ln for ln in text.split("\n") if not ln.lstrip().startswith("|")]
    text = "\n".join(lines)
    return re.sub(r"https?://\S+", " ", text)


def split_sentences(prose: str) -> list[str]:
    """Sentences of prose (newlines flattened); only pieces with letters count."""
    text = re.sub(r"\s+", " ", prose)
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.strip() for p in parts
            if p.strip() and re.search(r"[A-Za-zÀ-ÿ]", p)]


# --------------------------------------------------------------------------
# language + readability (R4)
# --------------------------------------------------------------------------

ES_MARKERS = {
    "de", "la", "los", "las", "que", "el", "en", "por", "para", "con", "una",
    "se", "su", "sus", "del", "al", "es", "son", "pero", "este", "esta", "esto",
    "como", "cómo", "qué", "si", "ha", "han", "ser", "está", "están", "fue",
    "todo", "todos", "entre", "sobre", "hasta", "desde", "cuando", "donde",
    "ese", "esa", "eso", "mi", "tu", "le", "nos", "ya", "muy", "sin", "cada",
    "también", "aunque", "porque", "más", "lo", "y",
}
EN_MARKERS = {
    "the", "and", "is", "are", "was", "were", "be", "for", "with", "that",
    "this", "these", "those", "from", "have", "has", "had", "you", "your",
    "but", "will", "can", "could", "should", "would", "when", "what", "where",
    "which", "who", "why", "how", "then", "than", "also", "into", "about",
    "after", "before", "their", "there", "they", "its", "of", "to", "in", "on",
    "at", "by", "as", "or", "if", "do", "does", "did", "all", "each", "more",
    "some", "such", "only", "over", "while", "during", "because", "we", "our",
    "us", "my", "been", "it", "i",
}
ES_MARKERS_FOR_EN = ES_MARKERS - {"a", "o", "e", "u"}  # single letters clash with English


def detect_language(text: str) -> str:
    """'es' or 'en' by function-word counts on stripped prose."""
    tokens = [t.lower() for t in WORD_RE.findall(strip_for_prose(text))]
    es = sum(1 for t in tokens if t in ES_MARKERS)
    en = sum(1 for t in tokens if t in EN_MARKERS)
    return "es" if es >= en else "en"


def syllables_es(word: str) -> int:
    """Spanish syllables by vowel groups ('h' between vowels is transparent)."""
    w = re.sub(r"(?<=[aeiouáéíóú])h(?=[aeiouáéíóú])", "", word.lower())
    return max(len(re.findall(f"[{VOWELS}]+", w)), 1)


def syllables_en(word: str) -> int:
    w = word.lower()
    n = len(re.findall(r"[aeiouy]+", w))
    if w.endswith("e") and n > 1 and not w.endswith(("le", "ee")):
        n -= 1
    return max(n, 1)


def _sentence_words(prose: str, syll_fn) -> tuple[list[str], list[str], float]:
    sentences = split_sentences(re.sub(r"^\s*#{1,6}\s.*$", "", prose, flags=re.M))
    words = [w for s in sentences for w in WORD_RE.findall(s)]
    syl = sum(syll_fn(w) for w in words)
    return sentences, words, (syl / len(words)) if words else 0.0


def szigriszt(prose: str) -> float | None:
    """R4 INFLESZ: 206.835 - 62.3*(syllables/words) - (words/sentences)."""
    sentences, words, syl_per_word = _sentence_words(prose, syllables_es)
    if not words or not sentences:
        return None
    return 206.835 - 62.3 * syl_per_word - (len(words) / len(sentences))


def flesch(prose: str) -> float | None:
    """R4 reference for English: Flesch Reading Ease (same bands, reference only)."""
    sentences, words, syl_per_word = _sentence_words(prose, syllables_en)
    if not words or not sentences:
        return None
    return 206.835 - 1.015 * (len(words) / len(sentences)) - 84.6 * syl_per_word


def readability_band(score: float | None) -> str:
    if score is None:
        return "n/a"
    if score < 40:
        return "very difficult"
    if score < 55:
        return "somewhat difficult"
    if score < 65:
        return "normal"
    if score <= 80:
        return "fairly easy"
    return "very easy"


# --------------------------------------------------------------------------
# R1 structure, R2 separation, R5 conventions
# --------------------------------------------------------------------------

BARE_STEP_RE = re.compile(r"^\s*STEP\s*\d+\s*/\s*\d+\s*$", re.I)
CLOSING_RE = re.compile(
    r"(closing|siguiente|pr[oó]ximo|next step|next:|what remains|still unknown|"
    r"queda por|pendiente|what to do next|next steps)", re.I)
SHOWN_RES = [
    re.compile(r"shown above", re.I),
    re.compile(r"see (?:the\s+)?above", re.I),
    re.compile(r"seen above", re.I),
    re.compile(r"se mostr[oó] arriba", re.I),
    re.compile(r"mostrado arriba", re.I),
    re.compile(r"ver(?:lo)? arriba", re.I),
    re.compile(r"se ve arriba", re.I),
]


def main_first(final_text: str) -> bool:
    """R1/R3: the first non-empty line is prose stating a result, not a
    heading, list, table or bare STEP line."""
    for line in strip_for_prose(final_text).split("\n"):
        line = line.strip()
        if not line:
            continue
        if re.match(r"^#{1,6}\s", line):
            return False
        if re.match(r"^[-*+]\s", line) or re.match(r"^\d+[.)]\s", line):
            return False
        if line.startswith("|"):
            return False
        if BARE_STEP_RE.match(line):
            return False
        return True
    return False


def has_closing(final_text: str) -> bool:
    """R1: the last block is a next step / open question / explicit closing."""
    blocks = [b for b in re.split(r"\n\s*\n", strip_for_prose(final_text).strip()) if b.strip()]
    if not blocks:
        return False
    last = blocks[-1]
    if "?" in last:
        return True
    # a closing is short; a long last block that merely mentions "próximos pasos"
    # mid-thought is not a closing
    if len(WORD_RE.findall(last)) > 40:
        return False
    return bool(CLOSING_RE.search(last))


def headings_count(text: str) -> int:
    """R2: ATX headings outside code blocks."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"```.*$", "", text, flags=re.S)
    return len(re.findall(r"^\s*#{1,6}\s+\S", text, re.M))


def details_separated(text: str) -> bool:
    """R2: code/long output belongs after the main text; >= 30 prose words must
    precede the first code block (or there is no code at all)."""
    m = re.search(r"^\s*(?:```|~~~)", text, re.M)
    if not m:
        return True
    before = text[:m.start()]
    return len(WORD_RE.findall(strip_for_prose(before))) >= 30


def lang_mix(text: str, lang: str) -> tuple[int, dict[str, int]]:
    """R5: words of the other language outside code, and which ones."""
    tokens = [t.lower() for t in WORD_RE.findall(strip_for_prose(text))]
    markers = EN_MARKERS if lang == "es" else ES_MARKERS_FOR_EN
    counts: dict[str, int] = {}
    for t in tokens:
        if t in markers:
            counts[t] = counts.get(t, 0) + 1
    return sum(counts.values()), counts


def shown_claims(text: str) -> tuple[int, list[str]]:
    """R5: 'shown above'-style claims about output not in the reply."""
    hits: list[str] = []
    for rx in SHOWN_RES:
        hits.extend(m.group(0).lower() for m in rx.finditer(text))
    return len(hits), sorted(set(hits))


def score_between_text(messages: list[str]) -> tuple[int, str | None]:
    """R5: assistant messages between tool calls must be the bare 'STEP k/N' line."""
    count = 0
    first: str | None = None
    for msg in messages:
        text = msg.strip()
        if not text or BARE_STEP_RE.match(text):
            continue
        count += 1
        if first is None:
            first = " ".join(text.split())[:160]
    return count, first


# --------------------------------------------------------------------------
# per-answer lint
# --------------------------------------------------------------------------

def lint_answer(final_text: str, lang: str | None = None,
                between_messages: list[str] | None = None) -> dict:
    """All metrics + PASS/FAIL per source for one final answer."""
    if lang is None:
        lang = detect_language(final_text)
    prose = strip_for_prose(final_text)
    prose_no_head = re.sub(r"^\s*#{1,6}\s.*$", "", prose, flags=re.M)

    sentences, words, _ = _sentence_words(prose, syllables_es if lang == "es" else syllables_en)
    n_words, n_sent = len(words), len(sentences)
    avg = round(n_words / n_sent, 1) if n_sent else 0.0
    sent_lens = [len(WORD_RE.findall(s)) for s in sentences]
    max_sw = max(sent_lens) if sent_lens else 0
    over40 = sum(1 for n in sent_lens if n > 40)
    paras = [p for p in re.split(r"\n\s*\n", prose_no_head) if p.strip()]
    paras_over5 = sum(1 for p in paras if len(split_sentences(p)) > 5)

    score = szigriszt(prose) if lang == "es" else flesch(prose)
    band = readability_band(score)

    hf, hc = main_first(final_text), has_closing(final_text)
    hc_count, ds = headings_count(final_text), details_separated(final_text)
    bt, bt_first = score_between_text(between_messages or [])
    lmc, lm_words = lang_mix(final_text, lang)
    sc, sc_phrases = shown_claims(final_text)

    p_r1 = hf and hc
    p_r2 = ds and (hc_count >= 1 or n_words < 200)
    p_r3 = over40 == 0 and avg <= 20 and paras_over5 == 0
    p_r4 = score is not None and score >= 55
    p_r5 = bt == 0 and lmc == 0 and sc == 0

    return {
        "lang": lang, "words": n_words, "sentences": n_sent,
        "main_first": hf, "has_closing": hc,
        "avg_sentence_words": avg, "max_sentence_words": max_sw,
        "sentences_over_40": over40, "paragraphs_over_5_sentences": paras_over5,
        "headings_count": hc_count, "details_separated": ds,
        "readability": round(score, 1) if score is not None else None,
        "band": band,
        "between_text": bt, "between_first": bt_first or "",
        "lang_mix_count": lmc,
        "lang_mix_words": "; ".join(f"{w}×{c}" for w, c in sorted(lm_words.items())),
        "shown_claims": sc, "shown_phrases": "; ".join(sc_phrases),
        "pass_R1": p_r1, "pass_R2": p_r2, "pass_R3": p_r3,
        "pass_R4": p_r4, "pass_R5": p_r5,
    }


# --------------------------------------------------------------------------
# per-session lint
# --------------------------------------------------------------------------

def assistant_messages(events: list[dict]) -> list[str]:
    """Text blocks of every assistant/message event, in file order."""
    msgs = []
    for ev in events:
        if ev.get("type") != "assistant/message":
            continue
        content = ((ev.get("data") or {}).get("message") or {}).get("content") or []
        text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
        if text.strip():
            msgs.append(text)
    return msgs


def _resolve(path_or_id, root: Path | None) -> Path:
    """resolve_session_path, plus unique-prefix support for bare ids."""
    try:
        return sessions.resolve_session_path(path_or_id, root)
    except sessions.SessionNotFound:
        sid = str(path_or_id)
        if not sid.startswith("session-"):
            sid = f"session-{sid}"
        base = Path(root) if root else sessions.SESSIONS_DIR
        matches = [m for m in sorted(base.glob(f"*/{sid}*")) if m.is_dir()]
        if len(matches) == 1:
            return sessions.resolve_session_path(matches[0], root)
        raise


def lint_session(path_or_id, root: Path | None = None) -> dict | None:
    """One row for one session, or None when it has no final answer."""
    path = _resolve(path_or_id, root)
    events = sessions._events(path)
    msgs = assistant_messages(events)
    if not msgs:
        return None
    info = sessions._parse(events)
    row = lint_answer(msgs[-1], between_messages=msgs[:-1])
    row.update({
        "id": info.get("id") or path.parent.name,
        "created": sessions._iso(info.get("created_ms")) or "",
        "cwd": info.get("cwd") or "",
        "preset": info.get("preset") or "",
        "path": str(path),
    })
    return row


def _header_of(log: Path) -> dict | None:
    """The 'session' event of a log without parsing the whole file."""
    try:
        for i, line in enumerate(sessions._iter_lines(log)):
            if i > 200:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "session":
                return ev
    except Exception:
        return None
    return None


def scan(root: Path | None = None, preset: str | None = None,
         created_from: datetime | None = None, created_to: datetime | None = None,
         created_after: datetime | None = None) -> list[tuple[Path, dict, datetime]]:
    """Sessions newest-first by createdAt, optionally filtered by preset/creation."""
    root = Path(root) if root else sessions.SESSIONS_DIR
    out = []
    for log in root.glob("*/*/session.v4.jsonl*"):
        if not log.is_file():
            continue
        ev = _header_of(log)
        if not ev or not isinstance(ev.get("createdAt"), (int, float)):
            continue
        if preset and ev.get("agentPreset") != preset:
            continue
        created = datetime.fromtimestamp(ev["createdAt"] / 1000, tz=timezone.utc)
        if created_from and created < created_from:
            continue
        if created_to and created > created_to:
            continue
        if created_after and created <= created_after:
            continue
        out.append((log, ev, created))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------

CSV_COLUMNS = [
    "id", "created", "preset", "lang", "words", "sentences",
    "main_first", "has_closing", "avg_sentence_words", "max_sentence_words",
    "sentences_over_40", "paragraphs_over_5_sentences", "headings_count",
    "details_separated", "readability", "band", "between_text", "between_first",
    "lang_mix_count", "lang_mix_words", "shown_claims", "shown_phrases",
    "pass_R1", "pass_R2", "pass_R3", "pass_R4", "pass_R5",
]


def write_csv(rows: list[dict], label: str) -> Path:
    out_dir = REPO_ROOT / "scratch" / "answer-lint"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{label}.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _flag(value) -> str:
    if isinstance(value, bool):
        return "PASS" if value else "FAIL"
    return str(value)


def print_table(rows: list[dict]) -> None:
    header = ("id", "lang", "words", "sent", "avg", "max", ">40", "p>5", "h", "det",
              "read", "band", "bt", "lm", "sc", "R1", "R2", "R3", "R4", "R5")
    print(" | ".join(header))
    for r in rows:
        print(" | ".join(str(x) for x in (
            r["id"][-12:], r["lang"], r["words"], r["sentences"],
            r["avg_sentence_words"], r["max_sentence_words"], r["sentences_over_40"],
            r["paragraphs_over_5_sentences"], r["headings_count"],
            _flag(r["details_separated"]), r["readability"], r["band"],
            r["between_text"], r["lang_mix_count"], r["shown_claims"],
            _flag(r["pass_R1"]), _flag(r["pass_R2"]), _flag(r["pass_R3"]),
            _flag(r["pass_R4"]), _flag(r["pass_R5"]),
        )))
    if rows:
        print(f"\nPASS rate per source (n={len(rows)}):")
        for src in ("R1", "R2", "R3", "R4", "R5"):
            n = sum(1 for r in rows if r[f"pass_{src}"])
            print(f"  {src}: {n}/{len(rows)} = {100.0 * n / len(rows):.0f}%")


def _parse_dt(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--label", required=True, help="CSV label: scratch/answer-lint/<label>.csv")
    ap.add_argument("--ids", help="comma-separated session ids (prefixes ok)")
    ap.add_argument("--preset", help="only sessions with this agentPreset")
    ap.add_argument("--created-from", help="inclusive, ISO 8601 with offset")
    ap.add_argument("--created-to", help="inclusive, ISO 8601 with offset")
    ap.add_argument("--created-after", help="exclusive, ISO 8601 with offset")
    ap.add_argument("--newest", type=int, help="keep only the newest N scanned sessions")
    ap.add_argument("--root", help="sessions root (default: ~/.local/share/deepseek-harness/sessions)")
    args = ap.parse_args(argv)

    root = Path(args.root) if args.root else None
    rows: list[dict] = []
    if args.ids:
        for sid in args.ids.split(","):
            sid = sid.strip()
            if not sid:
                continue
            row = lint_session(sid, root)
            if row is None:
                print(f"WARNING: {sid} has no final answer", file=sys.stderr)
            else:
                rows.append(row)
    else:
        scanned = scan(root, args.preset, _parse_dt(args.created_from),
                       _parse_dt(args.created_to), _parse_dt(args.created_after))
        for log, _ev, _created in scanned:
            if args.newest and len(rows) >= args.newest:
                break
            row = lint_session(log, root)
            if row is not None:
                rows.append(row)

    if not rows:
        print("no sessions matched", file=sys.stderr)
        return 1
    csv_path = write_csv(rows, args.label)
    print(f"label={args.label}  rows={len(rows)}  csv={csv_path}\n")
    print_table(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())