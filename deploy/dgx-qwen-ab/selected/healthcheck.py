import urllib.request
from pathlib import Path
key=Path('/run/secrets/qwen-api-key').read_text().strip()
r=urllib.request.Request('http://127.0.0.1:8009/health',headers={'Authorization':'Bearer '+key})
with urllib.request.urlopen(r,timeout=5) as response:
    assert response.status==200
