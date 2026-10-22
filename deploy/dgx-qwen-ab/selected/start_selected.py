#!/usr/bin/env python3
"""Start the measured secondary profile without changing the primary service."""
import json,signal,subprocess,sys,time,urllib.request
from pathlib import Path
ROOT=Path('/home/sjcta/.config/qwen-selected')
NAME='qwen38-uncensored-llm'  # Preserve existing lifecycle integrations.
PORTS=[8188,8189,8190,8191,8192,8193,8194,8195,8196,8197,8198,8199,8201,18215]
def available():
    mem={line.split(':')[0]:int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()}
    return mem['MemAvailable']/1024**2
if subprocess.run(['docker','inspect',NAME],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
    raise RuntimeError('Secondary container already exists; refusing duplicate')
listeners={int(line.split()[3].rsplit(':',1)[1]) for line in subprocess.check_output(['ss','-Hltn'],text=True).splitlines()}
if 8009 in listeners:raise RuntimeError('Port8009 already occupied')
if available()<60:raise RuntimeError('Need60GiB MemAvailable to load secondary safely')
for port in PORTS:
    if port not in listeners:continue
    with urllib.request.urlopen(f'http://127.0.0.1:{port}/queue',timeout=3) as response:q=json.load(response)
    if q['queue_running'] or q['queue_pending']:raise RuntimeError(f'Generation queue {port} is busy')
args=json.loads((ROOT/'command.json').read_text())
process=subprocess.Popen(args)
stopping=False
def stop(signum=None,frame=None):
    global stopping
    if not stopping:
        stopping=True
        subprocess.run(['docker','stop','-t','15',NAME],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
try:
    while process.poll() is None:
        if available()<20:
            print('Secondary stopping: MemAvailable below20GiB',flush=True);stop();break
        time.sleep(2)
finally:
    if process.poll() is None:stop()
sys.exit(process.wait())
