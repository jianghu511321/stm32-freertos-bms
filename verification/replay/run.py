#!/usr/bin/env python3
"""New, separate host-only five-frame replay comparison. No real CAN I/O."""
import argparse
from binascii import crc_hqx
from collections import Counter
import csv
import hashlib
import itertools
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1] / 'firmware/App'
RESULTS = HERE/'results'
SLOTS = set(range(0x500, 0x505))
EXPECTED = 60000

def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)

def sha256(path):
    out = hashlib.sha256()
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(65536), b''):
            out.update(block)
    return out.hexdigest()

def generate(tmp):
    exe = tmp/'encode'
    subprocess.run([os.environ.get('CC','cc'),'-O2','-std=c11','-Wall','-Wextra','-Werror','-pedantic',
                    '-I',APP/'Inc',APP/'Src/bms_filter.c', APP/'Src/bms_sensor_sim.c',
                    HERE/'encode.c','-o',exe],check=True)
    subprocess.run([exe, tmp/'frames.log', tmp/'reference.csv'],check=True)

def frames(file):
    for line in file:
        ts, dev, can = line.split()
        sec, us = ts[1:-1].split('.')
        check(dev=='vcan0' and int(us)%1000==0,'bad synthetic log format')
        ident, payload = can.split('#')
        yield int(sec)*1000+int(us)//1000, int(ident,16), bytes.fromhex(payload)

def decode(t, group):
    slots = {}
    for ident, payload in group:
        if ident not in SLOTS or ident in slots or len(payload) != 8:
            return 'malformed', None
        slots[ident] = payload
    if slots.keys()!=SLOTS:
        return 'missing', None
    data = b''.join(slots[i] for i in sorted(slots))
    if crc_hqx(data[:38],0xffff) != int.from_bytes(data[38:],'little'):
        return 'crc', None
    fields = struct.unpack('<I12H5h',data[:38])
    return 'ok', dict(timestamp_ms=t,sequence=fields[0],cells_mv=fields[1:13],
                      current_ca=fields[13],ntc_dc=fields[14:])

def mutate(k, group):
    # A priori schedule. An untouched group, or exactly one removed frame / changed data bit.
    pos = k%100
    repeat = k//100
    if pos==25:
        j = repeat%5
        return 'missing',j,None,group[:j]+group[j+1:]
    if pos==75:
        # Cycle through bits of the 34 measurement bytes, excluding sequence and CRC.
        bit = 32 + (repeat*137)%272
        j, off = divmod(bit,64)
        ident,payload = group[j]
        b = bytearray(payload)
        b[off//8] ^= 1<<(off%8)
        return 'crc', j, off, group[:j]+[(ident,bytes(b))]+group[j+1:]
    return 'ok',None,None,group

def check_stream(tmp):
    counts=Counter()
    slots=Counter()
    first=[]
    n=0
    with (tmp/'frames.log').open('r',encoding='ascii') as f, \
         (tmp/'reference.csv').open('r',encoding='ascii') as ref, \
         (tmp/'snapshots.jsonl').open('wb') as output, \
         (RESULTS/'injections.csv').open('w',encoding='utf-8',newline='') as log:
        writer=csv.writer(log,lineterminator='\n')
        writer.writerow(['index','timestamp_ms','event','slot_index','bit_in_slot_lsb0','detected_by'])
        for k,(t,group) in enumerate(itertools.groupby(frames(f),lambda x:x[0])):
            original=[(i,p) for _,i,p in group]
            status,s=decode(t,original)
            check(status=='ok' and t==k*10 and s['sequence']==k, 'uncorrupted check failed')
            line=json.dumps(s,separators=(',',':')).encode('utf-8')+b'\n'
            output.write(line)
            obj=json.loads(line)
            got=[obj['timestamp_ms'],obj['sequence'],*obj['cells_mv'],obj['current_ca'],*obj['ntc_dc']]
            check(got==[int(v) for v in ref.readline().split(',')],f'value mismatch at {k}')
            if k<3:
                first.append(line)
            expected,j,off,changed=mutate(k,original)
            observed,_=decode(t,changed)
            counts[observed]+=1
            if expected!='ok':
                event='drop' if expected=='missing' else 'flip'
                slots[event+str(j)]+=1
                writer.writerow([k,t,event,j,off,observed])
            check(expected==observed, f'fault check mismatch at {k}')
            n+=1
        check(n==EXPECTED and ref.readline()=='' and counts==dict(ok=58800,missing=600,crc=600),
              'trial or injection counts do not match')
    with (tmp/'frames.log').open('rb') as log:
        (RESULTS/'first_frames.log').write_bytes(b''.join(itertools.islice(log,15)))
    (RESULTS/'first_snapshots.jsonl').write_bytes(b''.join(first))
    return counts,slots

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--save-all',type=Path,help='Keep all three input/output files in a new directory')
    args=p.parse_args()
    RESULTS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        generate(tmp)
        counts,slots=check_stream(tmp)
        data={name:dict(bytes=(tmp/name).stat().st_size,sha256=sha256(tmp/name))
              for name in ('frames.log','snapshots.jsonl','reference.csv')}
        if args.save_all:
            import shutil
            args.save_all.mkdir(parents=True,exist_ok=False)
            for name in data:
                shutil.copyfile(tmp/name,args.save_all/name)
    baseline=data['frames.log']['bytes']
    encoded=data['snapshots.jsonl']['bytes']
    payload=EXPECTED*40
    metrics=dict(mode='Offline comparison, five frames per sample, user-defined C encoder and Python decoder',
                 frames=EXPECTED*5,records=EXPECTED,
                 matched_measurements=EXPECTED*17,measurement_mismatches=0,
                 drop_detected=counts['missing'],single_bit_detected=counts['crc'],
                 unaffected_controls=counts['ok'],false_alerts=0,per_slot=dict(sorted(slots.items())),
                 encoding='UTF-8 with LF, uncompressed',streams=data,binary_payload_bytes=payload,
                 reduction_pct_vs_candump_style_text=round(100*(1-encoded/baseline),6),
                 increase_pct_vs_payload=round(100*(encoded/payload-1),6))
    text=json.dumps(metrics,indent=2)+'\n'
    (RESULTS/'summary.json').write_text(text,encoding='utf-8')
    print(text)
if __name__=='__main__':
    main()
