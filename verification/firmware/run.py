#!/usr/bin/env python3
"""Repeat the BMS host experiment. This is a signal-domain test, not a timer."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import io
import json
import os
import re
import shutil
import subprocess
import numpy as np

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
APP = SRC/'firmware'/'App'
OUT = HERE/'results'
DT, N, RISE, FALL, TRIALS, SEED = 10, 1000, 300, 700, 30, 20261215
SHIFTS = (2, 3, 4)
LABELS = ['cell%d_mv'%i for i in range(1,13)] + ['current_ca'] + ['ntc%d_dc'%i for i in range(1,5)]
# Integer engineering ticks: 1 millivolt, 0.01 ampere, 0.1 degree Celsius.
BASE = np.array([3600]*12+[-1200]+[250]*4)
DELTA = np.array([200]*12+[1000]+[100]*4)
SIGMA = np.array([10]*12+[50]+[5]*4)
GROUPS = [('cell_voltage','mV',slice(0,12),1), ('pack_current','A',slice(12,13),0.01),
          ('ntc_temperature','degC',slice(13,17),0.1)]
STEADY = [(100,300),(400,700),(800,1000)]
CC = os.environ.get('CC','cc')
FLAGS=['-std=c11','-O2','-Wall','-Wextra','-Werror','-Wpedantic']

def check(ok, why):
    if not ok: raise RuntimeError(why)

def save_csv(name, rows):
    with (OUT/name).open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)

def run(argv,data=None):
    return subprocess.run(argv,check=True,input=data,stdout=subprocess.PIPE).stdout

def compile_host(tmp):
    def build(out,src,inc):
        # The transport layer requires the MCU HAL. Use the portable CMake core.
        sources = [APP / 'Src' / f'bms_{name}.c'
                   for name in ('can_protocol', 'filter', 'protection', 'sensor_sim')]
        run([CC, *FLAGS, '-I', inc, *sources, src, '-o', out])
    build(tmp/'unit', SRC/'tests'/'test_bms.c',APP/'Inc')
    test=run([tmp/'unit']).decode()
    check('all tests passed' in test,'upstream unit tests did not pass')
    (OUT/'upstream_tests.txt').write_text(test)
    paths={}
    for shift in SHIFTS:
        # Alternate coefficients are assigned in a temporary include tree only.
        # For the default, use the original sources and headers directly.
        inc=APP/'Inc'
        if shift!=3:
            inc=shutil.copytree(inc,tmp/f'inc_{shift}')
            header=inc/'bms_config.h'
            text,n=re.subn(r'(#define\s+BMS_FILTER_SHIFT\s+)3U\b',lambda m:m[1]+f'{shift}U',header.read_text())
            check(n==1,'did not locate default coefficient')
            header.write_text(text)
        paths[shift]=tmp/f'probe_{shift}'
        build(paths[shift],HERE/'src'/'probe.c',inc)
    return paths

def generate():
    ref=np.tile(BASE,(N,1))
    ref[RISE:FALL]+=DELTA
    data=[ref]
    for seed in range(SEED,SEED+TRIALS):
        rng=np.random.Generator(np.random.PCG64(seed))
        data.append(ref+np.rint(rng.normal(size=ref.shape)*SIGMA).astype(np.int32))
    data=np.stack(data).astype(np.int32)
    buf=io.BytesIO()
    np.savetxt(buf,np.column_stack((np.tile(np.arange(N),len(data)),data.reshape(-1,17))),fmt='%d')
    return data,buf.getvalue()

def verify_recursion(x,y,shift):
    # Independent integer reference for C99 division rounded towards zero.
    def trunc(a):
        return np.sign(a)*(np.abs(a)//scale)
    scale=2**shift
    state=x[:,0,:].astype(np.int64)*scale
    for t in range(N):
        if t: state+=trunc(x[:,t,:]*scale-state)
        check(np.array_equal(trunc(state),y[:,t,:]), f'fixed-point reference mismatch at {t}, shift {shift}')

def noise(signal,chan,factor):
    # Population SD after within-run, within-channel and within-plateau centering.
    blocks=[]; errors=[]
    for a,b in STEADY:
        u=signal[1:,a:b,chan]*factor
        target=(BASE[chan]+(DELTA[chan] if a>=RISE and a<FALL else 0))*factor
        blocks.append(u-u.mean(axis=1,keepdims=True))
        errors.append(u-target)
    residual=np.concatenate(blocks,axis=1)
    diff=np.concatenate(errors,axis=1)
    return np.sqrt(np.mean(residual**2,axis=(1,2))),np.mean(diff),np.sqrt(np.mean(diff**2))

def first_crossing(signal,chan,percent,up):
    # Reference the first changed input sample (delay zero), not the preceding one.
    a,b=(RISE,FALL) if up else (FALL,N)
    delta=DELTA[chan]
    v=signal[:,a:b,chan]
    change=v-BASE[chan] if up else BASE[chan]+delta-v
    mask=change*100>=percent*delta
    check(mask.any(axis=1).all(),'unreached threshold')
    return mask.argmax(axis=1)*DT

def rnd(x):
    return round(float(x),6)

def analyze(signals):
    table=[]; bytrial=[]
    for group,unit,channel,factor in GROUPS:
        raw,_,_=noise(signals[0],channel,factor)
        raw_pool=np.sqrt(np.mean(raw**2))
        for shift,sig in signals.items():
            sigmas,bias,rmse=noise(sig,channel,factor)
            sigma=np.sqrt(np.mean(sigmas**2))
            ratios=100*(1-sigmas/raw)
            up=first_crossing(sig,channel,90,True)
            down=first_crossing(sig,channel,90,False)
            half=first_crossing(sig,channel,50,True)
            check(np.ptp(up[0])==0 and np.ptp(down[0])==0,'clean replicates diverged')
            row={'group':group, 'unit':unit, 'shift':shift, 'alpha':1/2**shift,
                'config':{0:'raw',2:'comparison',3:'firmware',4:'comparison'}[shift],
                'sd':rnd(sigma), 'sd_reduction_pct':rnd(100*(1-sigma/raw_pool)),
                'per_run_reduction_min_pct':rnd(ratios.min()),'per_run_reduction_max_pct':rnd(ratios.max()),
                'bias':rnd(bias),'rmse':rnd(rmse),'clean_rise_t50_ms':int(half[0,0]),
                'clean_rise_t90_ms':int(up[0,0]),'clean_fall_t90_ms':int(down[0,0]),
                'noisy_rise_t90_p05_ms':rnd(np.percentile(up[1:],5)),
                'noisy_rise_t90_median_ms':rnd(np.median(up[1:])),
                'noisy_rise_t90_p95_ms':rnd(np.percentile(up[1:],95))}
            table.append(row)
            for i in range(TRIALS):
                bytrial.append(dict(seed=SEED+i,group=group,shift=shift,sd=rnd(sigmas[i]),
                                    sd_reduction_pct=rnd(ratios[i]),rise_t90_median_ms=rnd(np.median(up[i+1])),
                                    fall_t90_median_ms=rnd(np.median(down[i+1]))))
    save_csv('filter_metrics.csv',table)
    save_csv('by_seed.csv',bytrial)
    return table

def faults(exe):
    data=run([exe,'simulator'])
    (OUT/'simulator.csv').write_bytes(data)
    table=np.loadtxt(io.BytesIO(data),delimiter=',',skiprows=1,dtype=np.int64)
    check(table.shape==(6000,7) and np.array_equal(table[:,0],np.arange(6000)*DT),'simulator time grid')
    rows=[]
    for name,when,bit in [('cell5_overvoltage',10000,1),('ntc2_overtemperature',20000,4)]:
        for path,col in [('bypass',5),('firmware',6)]:
            active=(table[:,col]&bit)!=0
            edges=np.diff(np.r_[0,active.astype(int),0])
            rise=np.flatnonzero(edges==1)*DT
            fall=np.flatnonzero(edges==-1)*DT
            check(len(rise)==len(fall)==2,'missed/spurious injection')
            for k in range(2):
                start=when+30000*k
                end=start+2000
                check(start<=rise[k]<end<=fall[k]<end+5000,'unexpected flag window')
                rows.append(dict(event=name,cycle=k+1,path=path,injected_ms=start,
                                 flag_set_ms=int(rise[k]),trip_delay_ms=int(rise[k]-start),
                                 cleared_input_ms=end,flag_reset_ms=int(fall[k]),release_delay_ms=int(fall[k]-end)))
    check(not (table[:,5:] & ~5).any(),'unexpected fault bit')
    save_csv('fault_events.csv',rows)
    return rows

def main():
    OUT.mkdir(exist_ok=True)
    with TemporaryDirectory() as t:
        exe=compile_host(Path(t))
        x,data=generate()
        ys={0:x}
        for sh,prog in exe.items():
            result=run([prog,'stream'],data)
            y=np.loadtxt(io.BytesIO(result),dtype=np.int32).reshape(x.shape)
            verify_recursion(x,y,sh)
            ys[sh]=y
        table=analyze(ys)
        events=faults(exe[3])
        np.savez_compressed(OUT/'traces.npz',channel_names=LABELS,seeds=[-1]+list(range(SEED,SEED+TRIALS)),
                            time_ms=np.arange(N)*DT,raw=x,shift2=ys[2],shift3=ys[3],shift4=ys[4])
        cols=[np.arange(N)*DT,x[0,:,0],x[1,:,0],ys[3][1,:,0]]+[ys[i][0,:,0] for i in SHIFTS]
        np.savetxt(OUT/'cell1_example.csv',np.column_stack(cols),fmt='%d',delimiter=',',comments='',
                   header='time_ms,reference_mv,raw_seed1_mv,filtered_seed1_mv,clean_shift2_mv,clean_default_mv,clean_shift4_mv')
    summary=dict(execution='native C on host, synthetic inputs, no MCU timing',
                 period_ms=DT,replicates=TRIALS,seed_first=SEED,seed_last=SEED+TRIALS-1,
                 noisy_snapshots=TRIALS*N,noisy_values=TRIALS*N*17,clean_snapshots=N,
                 firmware_shift=3,reference_comparisons=sum(y.size for s,y in ys.items() if s),
                 steady_intervals_indices_half_open=STEADY,reference_errors=0,filter_metrics=table,fault_events=events)
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print('Firmware: upstream tests PASS. Fixed point comparisons:',summary['reference_comparisons'])
    for r in table:
        if r['group']=='cell_voltage':
            print(f"shift {r['shift']}: SD {r['sd']:.3f} mV, reduction {r['sd_reduction_pct']:.2f}%, rise t90 {r['clean_rise_t90_ms']} ms")
if __name__=='__main__':
    main()
