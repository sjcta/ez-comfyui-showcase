#!/usr/bin/env python3
"""Restore H3 curation fields without changing later access settings."""
import argparse
import json
import sqlite3
from pathlib import Path


def restore(project_root, backup_dir, dry_run=False):
    root, backup = Path(project_root), Path(backup_dir)
    original = json.loads((backup / 'metadata-before.json').read_text())
    rows = json.loads((backup / 'sqlite-before.json').read_text())
    path = root / 'data/wf_meta.json'
    current = json.loads(path.read_text())
    if set(original) - set(current):
        raise RuntimeError('Refuse incomplete catalog')
    if dry_run:
        return {'dry_run': True, 'entries': len(original)}
    conn = sqlite3.connect(root / 'data/generation.db')
    try:
        with conn:
            for name, old in original.items():
                for key in ('name', 'tags', 'enabled'):
                    if key in old:
                        current[name][key] = old[key]
                    else:
                        current[name].pop(key, None)
                before = rows[name]
                cursor = conn.execute("UPDATE workflow_meta SET name=?,tags_json=?,enabled=?,updated_at=datetime('now','localtime') WHERE filename=?", (before['name'], before['tags_json'], before['enabled'], name))
                if cursor.rowcount != 1:
                    raise RuntimeError(f'Missing database entry: {name}')
        temp = path.with_suffix('.restore.tmp')
        temp.write_text(json.dumps(current, ensure_ascii=False, indent=2) + '\n')
        temp.replace(path)
    finally:
        conn.close()
    return {'restored': len(original), 'permissions_changed': False, 'data_deleted': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--backup-dir', required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    print(json.dumps(restore(args.project_root, args.backup_dir, args.dry_run)))
