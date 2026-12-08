#!/usr/bin/env python3.11
"""Resource + functional benchmark for the mixed-kernel rollout CLI.

Builds 96 deterministic "usual rack" replays (8-14 slots, 4-20 probes,
1-8 forward ticks, 1-4 host restores), each driven through the real
``python3.11 -B -m kernel_rollout run`` entry point in ONE process, then
connects every receipt trail to the independent ``verify`` entry point.

Acceptance envelope from the repair brief (Python 3.11, one logical CPU):
from process start to the last receipt, the 96-rack replay must finish in
<= 5 s wall time and stay under 96 MiB peak RSS.

Run from the repository root:

    python3.11 -B scripts/bench_rollout.py
    taskset -c 0 python3.11 -B scripts/bench_rollout.py   # single CPU
"""
import json
import random
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kernel_rollout.control.session import Desk  # noqa: E402


def gen_domain_rack(rng):
    n = rng.randint(8, 14)
    host_count = rng.choice([2, 3, 3, 4, 4])
    hosts = [f'h{h}' for h in range(host_count)]
    slots, groups = {}, []
    i = h = 0
    while i < n:
        size = min(rng.choice([2, 2, 3, 3, 4]), n - i)
        host = hosts[h % host_count]
        members = [f'k{j:02d}' for j in range(i, i + size)]
        for slot in members:
            slots[slot] = host
        groups.append((host, members))
        i += size
        h += 1
    probes = []
    mags = [1, 2, 3, 5, 10, 20, 49, 65, 98, 100, 130]
    for p in range(rng.randint(4, 20)):
        changes = {}
        for _host, members in groups:
            mag = rng.choice(mags)
            changes[members[0]] = mag
            if len(members) >= 2:
                changes[members[1]] = -mag
            for extra in members[2:]:
                changes[extra] = rng.choice([0, 0, 0, rng.randint(-12, 12)])
        base = rng.choice([0, 0, 0, 0, 50, 300])
        kind = rng.choice(['wide', 'wide', 'mid', 'tight', 'endpoint'])
        if kind == 'wide':
            half = rng.randint(200, 600)
            low, high = base - half, base + half
        elif kind == 'mid':
            half = rng.choice([100, 130, 200, 300])
            low, high = base - half, base + half
        elif kind == 'tight':
            half = rng.choice([10, 30, 50, 80])
            low, high = -half, half
        else:
            edge = rng.choice([49, 65, 98, 100, 130])
            low, high = -edge, edge
        probes.append({'name': f'p{p:02d}', 'base': base,
                       'low': low, 'high': high, 'changes': changes})
    return {'rack': f'domain-{rng.randrange(1 << 24):06x}', 'slots': slots,
            'probes': probes, 'ticks': rng.choice([1, 2, 3, 4, 4, 5, 5, 6, 7, 8]),
            'abort': rng.choice([1, 2, 3, 3, 4, 4])}


def build_records(seed=20261208, count=96):
    rng = random.Random(seed)
    admitted, refused = [], []
    while len(admitted) < 84 or len(refused) < 12:
        manifest = gen_domain_rack(rng)
        state = Desk().handle({'op': 'open', 'manifest': manifest})['state']
        (admitted if state == 'opened' else refused).append(manifest)
    drivers = random.Random(seed + 7)
    drivers.shuffle(admitted)
    drivers.shuffle(refused)
    records = []
    for manifest in admitted[:84]:
        rec = {'manifest': manifest}
        mode = drivers.choice(['complete', 'complete-defer', 'cancel0',
                               'cancel1', 'cancel2', 'cancel-mid'])
        if mode in ('complete-defer', 'cancel1', 'cancel-mid') or drivers.random() < 0.35:
            rec['defer'] = f'k{drivers.randrange(len(manifest["slots"])):02d}'
        if mode == 'cancel0':
            rec['cancel_after'] = 0
        elif mode == 'cancel1':
            rec['cancel_after'] = 1
        elif mode == 'cancel2':
            rec['cancel_after'] = 2
        elif mode == 'cancel-mid':
            rec['cancel_after'] = drivers.randint(1, 4)
        records.append(rec)
    for manifest in refused[:12]:
        rec = {'manifest': manifest}
        if drivers.random() < 0.5:
            rec['defer'] = f'k{drivers.randrange(len(manifest["slots"])):02d}'
        if drivers.random() < 0.3:
            rec['cancel_after'] = drivers.choice([0, 1, 2])
        records.append(rec)
    drivers.shuffle(records)
    return records


def main():
    records = build_records()
    payload = ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in records)
    with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False) as fh:
        fh.write(payload)
        workload_path = Path(fh.name)
    try:
        t0 = time.perf_counter()
        run = subprocess.run([sys.executable, '-B', '-m', 'kernel_rollout', 'run'],
                             input=payload, text=True, capture_output=True, cwd=ROOT)
        wall = time.perf_counter() - t0
        rss_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        if run.returncode != 0:
            print(run.stderr)
            return 1
        outputs = [json.loads(line) for line in run.stdout.splitlines()]
        checks = [json.dumps({'manifest': r['manifest'], 'events': o['events']})
                  for r, o in zip(records, outputs)]
        verify = subprocess.run([sys.executable, '-B', '-m', 'kernel_rollout', 'verify'],
                                input='\n'.join(checks) + '\n', text=True,
                                capture_output=True, cwd=ROOT)
        if verify.returncode != 0:
            print(verify.stderr)
            return 1
        results = [json.loads(line) for line in verify.stdout.splitlines()]
        invalid = [r for r in results if not r['valid']]
        terminals = {}
        for out in outputs:
            state = out['events'][-1]['state']
            terminals[state] = terminals.get(state, 0) + 1
        print(f'records={len(records)} terminals={terminals} invalid_transcripts={len(invalid)}')
        print(f'run wall={wall*1000:.0f} ms (limit 5000) '
              f'peak_rss={rss_kib/1024:.1f} MiB (limit 96) workload={workload_path}')
        ok = not invalid and wall <= 5.0 and rss_kib <= 96 * 1024
        print('BENCH PASS' if ok else 'BENCH FAIL')
        return 0 if ok else 2
    finally:
        workload_path.unlink(missing_ok=True)


if __name__ == '__main__':
    raise SystemExit(main())
