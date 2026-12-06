#!/usr/bin/env python3
"""Download pinned weights with bounded bandwidth and verify before activation."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def main():
    manifest = json.loads(Path(sys.argv[1]).read_text())
    root = Path(sys.argv[2])
    root.mkdir(parents=True, exist_ok=True)
    verified = []
    for entry in manifest['files']:
        path = root / entry['path']
        path.parent.mkdir(parents=True, exist_ok=True)
        expected = entry.get('sha256')
        if not (path.is_file() and path.stat().st_size == entry['size']
                and expected and digest(path) == expected):
            stage = path.with_name(path.name + '.partial')
            url = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}/{entry['path']}"
            subprocess.run(['curl', '--fail', '--location', '--retry', '5',
                            '--retry-delay', '5', '--connect-timeout', '20',
                            '--max-time', '3600', '--limit-rate', '35M',
                            '--silent', '--show-error', '--output', str(stage), url], check=True)
            if stage.stat().st_size != entry['size']:
                raise RuntimeError(f"Size mismatch: {entry['path']}")
            if expected and digest(stage) != expected:
                raise RuntimeError(f"SHA256 mismatch: {entry['path']}")
            stage.replace(path)
        actual = digest(path)
        verified.append({'path': entry['path'], 'size': path.stat().st_size, 'sha256': actual})
        print(f"Verified {entry['path']} ({path.stat().st_size} bytes)", flush=True)
    report = {'repo': manifest['repo'], 'revision': manifest['revision'],
              'verified_at': time.time(), 'files': verified}
    (root / 'ez-verification.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
