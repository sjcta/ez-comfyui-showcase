"""Read the existing API credential inside the container; redact it from logs."""
import signal,subprocess,sys
from pathlib import Path
key=Path('/run/secrets/qwen-api-key').read_text().strip()
if not key: raise RuntimeError('API credential is empty')
child=subprocess.Popen([sys.executable,'-m','sglang.launch_server',*sys.argv[1:],'--api-key',key],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
def stop(signum,frame):
    if child.poll() is None: child.send_signal(signum)
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
for line in iter(child.stdout.readline,b''):
    sys.stdout.buffer.write(line.replace(key.encode(),b'[REDACTED]'));sys.stdout.buffer.flush()
sys.exit(child.wait())
