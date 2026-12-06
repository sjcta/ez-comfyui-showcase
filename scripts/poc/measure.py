#!/usr/bin/env python3
"""Run a command and sample system unified memory and child process GPU memory.

System memory includes other workloads; sampled peaks are lower bounds.
Stops only this process group if MemAvailable falls below the safety floor.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time


def memory():
    return {k:int(v.split()[0])*1024 for k,v in (line.split(':',1) for line in Path('/proc/meminfo').read_text().splitlines())}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--result',required=True)
    p.add_argument('--min-available-gib',type=float,default=20)
    p.add_argument('command',nargs=argparse.REMAINDER)
    a=p.parse_args()
    if Path(a.result).exists() or Path(a.result+'.log').exists():
        p.error('result/log already exists; use a fresh run name')
    cmd=a.command[1:] if a.command[:1]==['--'] else a.command
    if not cmd:
        p.error('a command is required after --')
    before=memory()
    if before['MemAvailable'] < a.min_available_gib*1024**3:
        raise SystemExit('BLOCKED: insufficient unified memory before launch')
    start=time.perf_counter()
    samples=[]
    stopped=False
    log=open(a.result+'.log','w')
    proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    while proc.poll() is None:
        m=memory()
        gpu=subprocess.run(['nvidia-smi','--query-compute-apps=pid,used_gpu_memory','--format=csv,noheader,nounits'],capture_output=True,text=True).stdout.strip()
        group_gpu=[]
        for row in gpu.splitlines():
            try:
                pid,mib=(x.strip() for x in row.split(','))
                if os.getpgid(int(pid))==proc.pid:
                    group_gpu.append(float(mib))
            except (ValueError,ProcessLookupError,PermissionError):
                continue
        samples.append({'seconds':time.perf_counter()-start,'MemAvailable':m['MemAvailable'],
            'system_used_bytes':m['MemTotal']-m['MemAvailable'],'SwapFree':m['SwapFree'],'gpu_processes':gpu,
            'poc_group_gpu_mib':sum(group_gpu) if group_gpu else None})
        if m['MemAvailable'] < a.min_available_gib*1024**3:
            stopped=True
            os.killpg(proc.pid,signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
            break
        time.sleep(0.5)
    rc=proc.wait()
    log.close()
    result={'command':cmd,'pid':proc.pid,'exit_code':rc,'status':'BLOCKED_MEMORY' if stopped else ('PASS' if rc==0 else 'FAILED'),
        'wall_seconds':time.perf_counter()-start,'baseline':before,'samples':samples,
        'sampled_peak_system_used_bytes':max((s['system_used_bytes'] for s in samples),default=None),
        'minimum_available_bytes':min((s['MemAvailable'] for s in samples),default=None)}
    Path(a.result).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('samples','baseline','command')}))
    raise SystemExit(rc if not stopped else 75)


if __name__=='__main__':
    main()
