"""One adoption ledger for every output class.

A person looks at a candidate and adopts or rejects it. Each decision is one JSON line with the
file's SHA-256, so a decision holds only for the exact bytes it was made on: a changed file is a
candidate again. The latest line for a hash wins. Nothing here decides for the person.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = ('ADOPTED', 'REJECTED')
DEFAULT = 'workspace/adoptions.jsonl'
RUN_RECORDS = ('run_manifest.json', 'animation_manifest.json', 'receipt.json', 'factory_receipt.json')
FIELDS = ('schema', 'decision', 'file', 'sha256', 'bytes', 'run', 'run_record', 'run_record_sha256',
          'by', 'reason', 'at')


def _sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _run_record(run):
    for name in RUN_RECORDS:
        if (run / name).is_file():
            return run / name
    return None


def decide(ledger, file, decision, *, reason, by='user', run=None):
    """Append one decision for ``file`` and return the written entry.

    ``run`` is the run folder the file came from. When omitted, the nearest parent folder holding a
    run record is used. The run record's hash is kept with the decision.
    """
    if decision not in DECISIONS:
        raise ValueError(f'Decision must be one of {DECISIONS}')
    if not str(reason).strip() or not str(by).strip():
        raise ValueError('A reason and who decided are required')
    file = Path(file).resolve(strict=True)
    if not file.is_file():
        raise ValueError(f'Not a file: {file}')
    if run is None:
        run = next((parent for parent in file.parents if _run_record(parent)), None)
    record = _run_record(Path(run).resolve()) if run is not None else None
    entry = {'schema': 1, 'decision': decision, 'file': str(file), 'sha256': _sha(file), 'bytes': file.stat().st_size,
             'run': str(Path(run).resolve()) if run is not None else None,
             'run_record': str(record) if record else None, 'run_record_sha256': _sha(record) if record else None,
             'by': str(by).strip(), 'reason': str(reason).strip(),
             'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    ledger = Path(ledger)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n')
    return entry


def entries(ledger):
    """Every decision in order. A malformed line is an error, never skipped."""
    ledger = Path(ledger)
    if not ledger.is_file():
        return []
    rows = []
    for number, line in enumerate(ledger.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if (not isinstance(row, dict) or set(row) != set(FIELDS) or row['decision'] not in DECISIONS
                or not isinstance(row['sha256'], str) or len(row['sha256']) != 64):
            raise ValueError(f'ADOPTION_LEDGER_INVALID: line {number}')
        rows.append(row)
    return rows


def decisions(ledger):
    """SHA-256 to the latest decision on those bytes."""
    return {row['sha256']: row['decision'] for row in entries(ledger)}


def decision_for(ledger, file):
    """The latest decision on the current bytes of ``file``, or CANDIDATE."""
    return decisions(ledger).get(_sha(file), 'CANDIDATE')
