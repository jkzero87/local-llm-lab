#!/usr/bin/env python3
"""Per-task metrics from local agent task transcripts (manos/runs/<task_id>/).

Usage: python3 tools/agent_audit.py manos/runs [--since YYYY-MM-DD]

Read-only on the data; writes nothing except stdout. Stdlib only.

Events seen in transcript.jsonl: session, status, thinking, tool_call,
tool_result, text, final, error. Missing event types are reported as "n/a";
values are never guessed.
"""
import argparse
import json
import os
import sys
from datetime import date

MAX_ARG_LEN = 120


def load_events(path):
    events = []
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                events.append({'type': '<unparseable>', 'raw': line})
    return events


def canon(input_obj):
    return json.dumps(input_obj, sort_keys=True, separators=(',', ':'), default=str)


def analyze_run(run_dir):
    meta_path = os.path.join(run_dir, 'meta.json')
    transcript_path = os.path.join(run_dir, 'transcript.jsonl')

    meta = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, 'r', encoding='utf-8') as f:
                meta = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            meta = {'_error': str(e)}

    events = load_events(transcript_path) if os.path.exists(transcript_path) else []

    r = {
        'task_id': meta.get('task_id') or os.path.basename(run_dir.rstrip('/')),
        'repo': os.path.basename(meta.get('repo', '').rstrip('/')) if meta.get('repo') else 'n/a',
        'status': meta.get('status', 'n/a'),
        'start': meta.get('start'),
        'start_ts': meta.get('start_ts') if isinstance(meta.get('start_ts'), (int, float)) else None,
        'end_ts': meta.get('end_ts') if isinstance(meta.get('end_ts'), (int, float)) else None,
        'wall_s': None,
        'tool_calls': 0,
        'tools': {},
        'failed': 0,
        'failed_call_ids': [],
        'repeated_groups': [],   # list of (tool, arg_sig, count)
        'repeated_count': 0,     # extra occurrences (beyond the first)
        'rereads': {},           # path -> total read-call count
        'reread_count': 0,       # re-read occurrences (beyond the first read of a path)
        'bytes_results': 0,
        'text_chars': 0,
        'thinking_chars': 0,
        'final_reason': None,
        'n_a': set(),
        'meta_tool_calls': meta.get('tool_calls'),
        'have_transcript': bool(events),
    }

    if not events:
        r['n_a'] = {'transcript events'}
        return r

    # wall time
    if r['start_ts'] is not None and r['end_ts'] is not None:
        r['wall_s'] = max(0.0, r['end_ts'] - r['start_ts'])
    else:
        r['n_a'].add('wall_s')

    seen_args = {}
    read_paths = []

    for ev in events:
        t = ev.get('type')
        if t == 'tool_call':
            tool = ev.get('tool') or 'n/a'
            inp = ev.get('input', {}) if isinstance(ev.get('input'), dict) else {'_raw': ev.get('input')}
            r['tool_calls'] += 1
            r['tools'][tool] = r['tools'].get(tool, 0) + 1
            sig = canon(inp)
            seen_args[(tool, sig)] = seen_args.get((tool, sig), 0) + 1
            if tool == 'read':
                path = inp.get('file_path') or inp.get('path')
                if isinstance(path, str) and path:
                    read_paths.append(path)
        elif t == 'tool_result':
            res = ev.get('result')
            if res is None:
                res = ''
            r['bytes_results'] += len(str(res).encode('utf-8'))
            if ev.get('status') != 'completed':
                r['failed'] += 1
                r['failed_call_ids'].append(ev.get('callId', '?'))
        elif t == 'text':
            txt = ev.get('text')
            if isinstance(txt, str):
                r['text_chars'] += len(txt)
        elif t == 'thinking':
            txt = ev.get('text')
            if isinstance(txt, str):
                r['thinking_chars'] += len(txt)
        elif t == 'final':
            reason = ev.get('reason')
            if isinstance(reason, dict) and reason.get('kind'):
                r['final_reason'] = str(reason['kind'])
            elif isinstance(reason, str):
                r['final_reason'] = reason
            elif r['final_reason'] is None:
                r['final_reason'] = 'n/a'

    # repeated calls: groups with count > 1 (count extra occurrences)
    for (tool, sig), n in seen_args.items():
        if n > 1:
            r['repeated_groups'].append((tool, sig, n))
            r['repeated_count'] += n - 1

    # re-reads: read calls whose path was already read earlier in this task
    path_count = {}
    for path in read_paths:
        path_count[path] = path_count.get(path, 0) + 1
    for path, n in path_count.items():
        if n > 1:
            r['rereads'][path] = n
            r['reread_count'] += n - 1

    # n/a tracking
    if not any(ev.get('type') == 'tool_call' for ev in events):
        r['n_a'].add('tool_calls')
    if not any(ev.get('type') == 'tool_result' for ev in events):
        r['n_a'].add('bytes_results')
        r['n_a'].add('failed')
    if not any(ev.get('type') == 'text' for ev in events):
        r['n_a'].add('text_chars')
    if not any(ev.get('type') == 'thinking' for ev in events):
        r['n_a'].add('thinking_chars')
    if r['final_reason'] is None:
        r['n_a'].add('final_reason')
    if not any(ev.get('type') == 'final' for ev in events):
        r['n_a'].add('final_reason')

    return r


def fmt_wall(w):
    if w is None:
        return 'n/a'
    return f'{w:.1f}'


def cell(v, is_na):
    if is_na:
        return 'n/a'
    return str(v)


def main():
    ap = argparse.ArgumentParser(description='Per-task metrics from manos transcripts')
    ap.add_argument('run_dir', help='directory containing run subdirectories')
    ap.add_argument('--since', default=None, metavar='YYYY-MM-DD',
                    help='only include runs with start >= this date')
    args = ap.parse_args()

    since_date = None
    if args.since:
        try:
            y, m, d = map(int, args.since.split('-'))
            since_date = date(y, m, d)
        except ValueError:
            print(f'error: invalid --since date {args.since!r} (expected YYYY-MM-DD)', file=sys.stderr)
            sys.exit(2)

    run_dirs = [os.path.join(args.run_dir, d) for d in os.listdir(args.run_dir)]
    run_dirs = sorted(d for d in run_dirs if os.path.isdir(d))

    runs = []
    for d in run_dirs:
        meta_path = os.path.join(d, 'meta.json')
        start = None
        if os.path.exists(meta_path):
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    meta = json.load(f)
                start = meta.get('start')
            except Exception:
                start = None
        if since_date and isinstance(start, str):
            try:
                run_date = date.fromisoformat(start[:10])
                if run_date < since_date:
                    continue
            except ValueError:
                pass  # keep runs whose start we cannot parse
        runs.append(analyze_run(d))

    runs.sort(key=lambda r: (r['start_ts'] if r['start_ts'] is not None else float('inf'), r['task_id']))

    def tools_str(tools):
        if not tools:
            return 'n/a'
        return ' '.join(f'{k}:{v}' for k, v in sorted(tools.items()))

    print('| task_id | repo | status | wall_s | tool_calls | calls by tool | failed | repeated | re-reads | bytes_results | text_chars | thinking_chars | final_reason |')
    print('|---|---|---|---|---|---|---|---|---|---|---|---|---|')

    for r in runs:
        na = r['n_a']
        tc = cell(r['tool_calls'], 'tool_calls' in na or not r['have_transcript'])
        failed = cell(r['failed'], ('failed' in na) or not r['have_transcript'])
        bytes_ = cell(r['bytes_results'], ('bytes_results' in na) or not r['have_transcript'])
        text_c = cell(r['text_chars'], 'text_chars' in na or not r['have_transcript'])
        think_c = cell(r['thinking_chars'], 'thinking_chars' in na or not r['have_transcript'])
        final_r = cell(r['final_reason'] if r['final_reason'] else 'n/a',
                       'final_reason' in na or not r['have_transcript'])
        print('| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            r['task_id'],
            r['repo'],
            r['status'],
            fmt_wall(r['wall_s']),
            tc,
            tools_str(r['tools']),
            failed,
            ('n/a' if ('tool_calls' in na or not r['have_transcript']) else str(r['repeated_count'])),
            ('n/a' if not r['have_transcript'] else str(r['reread_count'])),
            bytes_,
            text_c,
            think_c,
            final_r if final_r != 'n/a' else 'n/a'))

    # totals
    tot_wall = sum(r['wall_s'] for r in runs if r['wall_s'] is not None)
    tot_tc = sum(r['tool_calls'] for r in runs)
    tot_failed = sum(r['failed'] for r in runs)
    tot_repeated = sum(r['repeated_count'] for r in runs)
    tot_rereads = sum(r['reread_count'] for r in runs)
    tot_bytes = sum(r['bytes_results'] for r in runs)
    tot_text = sum(r['text_chars'] for r in runs)
    tot_think = sum(r['thinking_chars'] for r in runs)
    all_tools = {}
    for r in runs:
        for k, v in r['tools'].items():
            all_tools[k] = all_tools.get(k, 0) + v

    print('| **Totals** | | | %.1f | %d | %s | %d | %d | %d | %d | %d | %d | |' % (
        tot_wall, tot_tc, tools_str(all_tools), tot_failed, tot_repeated,
        tot_rereads, tot_bytes, tot_text, tot_think))

    print()
    print('## Per-task details')
    for r in runs:
        print(f'\n### {r["task_id"]}')
        if r['rereads']:
            print('Re-read paths:')
            for path, n in sorted(r['rereads'].items(), key=lambda kv: -kv[1]):
                print(f'- {path}: {n} reads ({n - 1} re-read{"s" if n > 2 else ""})')
        else:
            print('Re-read paths: none')
        if r['repeated_groups']:
            print('Repeated calls:')
            for tool, sig, n in r['repeated_groups']:
                arg_disp = sig[:MAX_ARG_LEN] + ('…' if len(sig) > MAX_ARG_LEN else '')
                print(f'- {tool} x{n}: {arg_disp}')
        else:
            print('Repeated calls: none')

    print()
    print('## Not present in events (n/a)')
    any_na = False
    for r in runs:
        na = sorted(set(r['n_a']))
        if na:
            any_na = True
            print(f'- {r["task_id"]}: {", ".join(na)}')
    if not any_na:
        print('- (none)')

    print()
    print('## Totals check vs meta.json')
    meta_sum = sum(r['meta_tool_calls'] for r in runs if isinstance(r['meta_tool_calls'], int))
    print(f'- sum of meta.json tool_calls: {meta_sum}')
    print(f'- sum of transcript tool_call events: {tot_tc}')
    for r in runs:
        mc = r['meta_tool_calls']
        if mc != r['tool_calls']:
            print(f'- {r["task_id"]}: meta.json tool_calls={mc} vs transcript={r["tool_calls"]}')


if __name__ == '__main__':
    main()
