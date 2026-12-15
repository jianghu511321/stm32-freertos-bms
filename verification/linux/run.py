#!/usr/bin/env python3
"""Offline BMS gateway, application integration and ring logic verification."""
from pathlib import Path
from decimal import Decimal
from hashlib import sha256
from itertools import zip_longest
from collections import Counter
import argparse
import csv
import json
import os
import re
import subprocess as sp
import tempfile

BASE = Path(__file__).resolve().parent
UP = BASE.parents[1]
APP = UP / 'firmware/App'
GATEWAY = UP / 'linux/userspace/bms_gateway.c'
MODULE = UP / 'linux/kernel/bms_can_monitor.c'
RESULTS = BASE / 'results'
ENV = dict(os.environ, LC_ALL='C')
CC = [os.environ.get('CC', 'cc'), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror']
CHECKED = b'checked socket arguments, eight CAN filters and bind arguments'


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def run(cmd, **kwargs):
    proc = sp.run([str(x) for x in cmd], env=ENV, check=True, timeout=120, **kwargs)
    return proc


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def save_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def build(tmp):
    # Build the original gateway with no adaptations too, for compile-only verification.
    run(CC + [GATEWAY, '-o', tmp / 'gateway_native'])
    wrap = ['-Wl,--wrap=' + x for x in ('socket', 'ioctl', 'setsockopt', 'bind', 'read', 'close')]
    run(CC + [GATEWAY, BASE / 'tests/mock_can.c', *wrap, '-o', tmp / 'gateway'])
    app = [APP / 'Src' / ('bms_' + x + '.c')
           for x in ('sensor_sim', 'filter', 'protection', 'can_protocol')]
    run(CC + ['-I', APP / 'Inc', BASE / 'tests/generate.c', *app, '-o', tmp / 'generate'])
    src = MODULE.read_bytes()
    # Only code from the first local define through stats_show, byte for byte.
    core = src[src.index(b'#define BMS_CAN_BASE_ID'):src.index(b'static int __init')]
    (tmp / 'ring_core.inc').write_bytes(core)
    run(CC + ['-I', tmp, BASE / 'tests/ring_host.c', '-o', tmp / 'ring'])
    return sha256(core).hexdigest()


def gateway_cases(tmp):
    # Read the repository's sample as text. Never run the upstream shell script.
    script = (UP / 'linux/scripts/send_demo_frames.sh').read_text()
    payloads = re.findall(r'(30[0-7])#\$\{sequence\}([A-F0-9]{12})', script)
    check([int(i, 16) for i, _ in payloads] == list(range(0x300, 0x308)), 'bad example')
    demo = [f'{id_} 8 0100{data}' for id_, data in payloads]
    expected = dict(sequence=1, uptime_ms=10000, cells_mv=list(range(3650,3684,3)),
                    pack_mv=43998, current_a=-12.50, ntc_c=[25,25.5,26,26.5],
                    min_cell_mv=3650,max_cell_mv=3683, faults=0,dropped=0,state=0)
    cases, traces = [], []

    def test(label, frames, expect, scope='conformance'):
        inp = ('\n'.join(frames)+'\n').encode('ascii')
        proc = run([tmp / 'gateway', 'mock0'], input=inp, capture_output=True)
        check(CHECKED in proc.stderr, 'Socket argument validation missing')
        got = [json.loads(line) for line in proc.stdout.splitlines()]
        check(got == expect, f'{label}: {got!r} != {expect!r}')
        cases.append(dict(case=label, scope=scope, frames=len(frames),
                          expected_records=len(expect), actual_records=len(got), result='pass'))
        traces.append(dict(case=label, frames=frames, output=got))

    def seq(n):
        return [s[:6] + n.to_bytes(2, "little").hex().upper() + s[10:] for s in demo]

    test('upstream_demo', demo, [expected])
    test('reverse_order', demo[::-1], [expected])
    test('duplicate_before_completion', demo[:4] * 2 + demo[4:], [expected])
    for i in range(8):
        test('omit_%03x' % (0x300+i), demo[:i] + demo[i+1:], [])
    test('new_sequence_discards_partial', demo[:7] + seq(2)[7:], [])
    test('recovery_after_sequence_change', demo[:7] + seq(2), [dict(expected, sequence=2)])
    test('sequence_wrap', seq(65535) + seq(0),
         [dict(expected, sequence=n) for n in (65535,0)])
    for k, first in [('short_dlc','300 7'),('extended','80000300 8'),('remote','40000300 8'),
                     ('low_id','2FF 8'),('high_id','308 8')]:
        test(k, [first + demo[0][5:]] + demo[1:], [])
    # Two limitations observed, not tests of successful fault detection.
    changed = list(demo)
    changed[0] = changed[0].replace('420E','430E')
    test('payload_one_bit_changed', changed, [dict(expected, cells_mv=[3651]+expected['cells_mv'][1:])],
         'behavior_only')
    test('complete_duplicate', demo + demo, [expected, expected], 'behavior_only')
    save_csv(RESULTS / 'gateway_cases.csv', cases)
    save_json(RESULTS / 'gateway_traces.json', traces)
    return dict(conformance_passed=sum(r['scope']=='conformance' for r in cases),
                behavior_probes=sum(r['scope']=='behavior_only' for r in cases),
                missing_slot_no_output_cases=8, one_bit_payload_change_emitted=True,
                full_duplicate_emits_twice=True, can_filter_arguments_checked=8)


def integration(tmp, stream_dir):
    frames, reference, output = [stream_dir / x for x in ('frames.txt','reference.csv','gateway.jsonl')]
    with frames.open('wb') as out:
        run([tmp/'generate', reference], stdout=out)
    with frames.open('rb') as src, output.open('wb') as out:
        proc = run([tmp/'gateway','mock0'], stdin=src, stdout=out, stderr=sp.PIPE)
        check(CHECKED in proc.stderr, 'Socket setup not checked')
    with frames.open('rb') as f:
        frame_count = sum(1 for _ in f)
    check(frame_count == 300000, 'Incorrect frame count')
    snapshots = 0
    by_fault = Counter()
    sample_rows = []
    prior_flag = None
    with reference.open() as src, output.open() as produced:
        next(src)
        for i,(ref,line) in enumerate(zip_longest(src, produced)):
            check(ref and line, f'Stream length mismatch at index {i}')
            vals = [int(x) for x in ref.split(',')]
            seq, ms, cells, current, temps, flags = (vals[0], vals[1], vals[2:14],
                                                     vals[14], vals[15:19], vals[19])
            check(len(vals)==20 and seq==i and ms==10*i, f'Bad fixture row {i}')
            # Decimal comparison avoids round-off when recovering centiamps and 0.1 °C.
            expect = dict(sequence=seq,uptime_ms=ms,cells_mv=cells,pack_mv=sum(cells),
                          current_a=Decimal(current)/100,ntc_c=[Decimal(v)/10 for v in temps],
                          min_cell_mv=min(cells),max_cell_mv=max(cells),faults=flags,
                          dropped=0,state=int(flags!=0))
            got = json.loads(line, parse_float=Decimal)
            check(got == expect, f'Mismatch at snapshot {i}: {got!r} != {expect!r}')
            snapshots += 1
            by_fault[flags] += 1
            if flags != prior_flag or i==37499:
                sample_rows.append(line)
            prior_flag = flags
    check(snapshots == 37500, 'Incorrect snapshot count')
    (RESULTS/'gateway_examples.jsonl').write_text(''.join(sample_rows))
    with frames.open() as f:
        (RESULTS/'first_snapshot_frames.txt').write_text(''.join(next(f) for _ in range(8)))
    return dict(frames=frame_count, frames_per_snapshot=8, records=snapshots,
                signals_per_snapshot=17, measurement_values_checked=snapshots*17,
                measurement_mismatches=0, full_record_mismatches=0,
                record_counts_by_fault_bitmask=dict(sorted(by_fault.items())),
                sha256={p.name:sha256(p.read_bytes()).hexdigest() for p in [frames,reference,output]})


def ring_cases(tmp):
    rows=[]
    for n in (0,8,127,128,129,256,300,1024):
        p = run([tmp/'ring', n], capture_output=True, text=True)
        stats = {k:int(v) for k,v in [s.split('=') for s in p.stderr.splitlines()]}
        start = max(0,n-128)
        check(stats==dict(received=n,overwritten=start,buffered=min(n,128),capacity=128),
              f'Bad counters for n={n}: {stats!r}')
        records=p.stdout.splitlines()
        check(len(records)==n-start, f'Bad size for n={n}')
        for i,line in enumerate(records,start):
            ts,ident,dlc,*payload=line.split()
            check(int(ts)==1000000000+i*1000 and int(ident,16)==0x300+i%8 and dlc=='[8]'
                  and bytes.fromhex(' '.join(payload))==i.to_bytes(8,'little'),
                  f'Unexpected record: {line!r}')
        rows.append(dict(**stats,first_index=start if n else '',last_index=n-1 if n else '',
                         timestamp_and_data_order='pass' if n else 'empty'))
        if n==300:
            (RESULTS/'ring_300_frames.txt').write_text(p.stdout)
    save_csv(RESULTS/'ring_cases.csv',rows)
    return dict(cases=len(rows), records_verified=sum(r['buffered'] for r in rows),
                capacity=128, example_300=rows[-2], time_source='synthetic', concurrency='none')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--save-all',type=Path,metavar='NEW_DIRECTORY',
                    help='Keep the complete input, reference CSV and gateway JSONL.')
    args=ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    summary = dict(mode='Linux userspace, wrapped SocketCAN I/O, single-thread ring')
    with tempfile.TemporaryDirectory(prefix='bms_test_', dir=BASE) as temp_name:
        tmp=Path(temp_name)
        summary['ring_extracted_sha256']=build(tmp)
        summary['gateway']=gateway_cases(tmp)
        if args.save_all:
            args.save_all.mkdir(parents=True,exist_ok=False)
        summary['integration']=integration(tmp,args.save_all or tmp)
        summary['ring']=ring_cases(tmp)
    save_json(RESULTS/'summary.json',summary)
    print('PASS: 300,000 frames -> 37,500 JSON snapshots. All 637,500 measurements matched.')
    print('Gateway cases and host-side ring checks passed. No live CAN or kernel tests.')


if __name__=='__main__':
    main()
