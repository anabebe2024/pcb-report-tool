"""Plain filesystem primitives; no managed-JSON routing or business transactions."""
import hashlib
import json
from pathlib import Path


def digest(path, algorithm='sha256'):
    """Hash file bytes; callers must preserve their persisted algorithm protocol."""
    value=hashlib.new(algorithm)
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def write_json(path, data):
    """Existing raw JSON contract: mkdir parents, UTF-8, indent=2, no ASCII escaping."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
