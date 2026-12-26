"""Read-only result contract (result_v1) for existing production paths.

Internal return value only: no manifest, approval or budget schema changes, and nothing here
grants permission to run, approve or copy. See docs/factory/asset-engine/engine.md.
"""
import hashlib
import json
from pathlib import Path

from .artifacts import ArtifactError, describe, select_artifacts
from .state import apply_decisions, attach, blocked, classify, reason, validate_result

KINDS = ('STATIC_RUN', 'FACTORY_RECEIPT', 'PIXEL64_BUILD', 'VARIANT', 'AUDIO_RUN', 'MODEL_RUN', 'MOTION_RUN')
_READERS = {}

__all__ = ['ArtifactError', 'KINDS', 'apply_decisions', 'attach', 'blocked', 'classify', 'describe', 'load_cases',
           'register_reader', 'select_artifacts', 'summarize_run', 'validate_result']


def register_reader(kind, reader):
    """Register the verifier for one record kind. Called once per kind by the integration step."""
    if kind not in KINDS or not callable(reader):
        raise ValueError('Unknown result kind or reader')
    if kind in _READERS:
        raise ValueError(f'A reader for {kind} is already registered')
    _READERS[kind] = reader


def _stopped(execution, code, stage):
    return {'version': 1, 'execution': execution, 'engine_status': None, 'technical_qa': 'UNKNOWN',
            'review': 'NOT_ELIGIBLE', 'dispatch': 'UNKNOWN', 'artifacts': [],
            'blocked_reason': reason(code, stage), 'next_actions': ['INSPECT_EVIDENCE'],
            'game_ready': False}


def summarize_run(path, *, kind, resolver, expected_sha256=None, decisions=None, **verification):
    """Summarize one existing record as result_v1 through the verifier registered for ``kind``.

    ``kind`` is stated by the caller, never guessed from the file name. Stronger checks the
    format already has (plan and receipt hashes, allowed roots) are passed through
    ``verification``; evidence that cannot be supplied or checked yields an unverified result.
    ``decisions`` (SHA-256 to ADOPTED/REJECTED, from the adoption ledger) is applied last.
    """
    if kind not in KINDS:
        raise ValueError('Unknown result kind')
    try:
        record = resolver(path, strict=False)
    except ValueError:
        return _stopped('BLOCKED', 'OUTSIDE_ROOT', 'INTEGRITY')
    if not record.exists():
        return _stopped('UNKNOWN', 'MISSING_RECORD', 'EVIDENCE')
    if expected_sha256 is not None:
        try:
            actual = hashlib.sha256(record.read_bytes()).hexdigest()
        except OSError:
            return _stopped('UNKNOWN', 'UNVERIFIED_RECORD', 'EVIDENCE')
        if actual != expected_sha256:
            return _stopped('BLOCKED', 'HASH_MISMATCH', 'INTEGRITY')
    reader = _READERS.get(kind)
    if reader is None:
        return _stopped('UNKNOWN', 'READER_NOT_REGISTERED', 'EVIDENCE')
    try:
        result = reader(record, resolver=resolver, **verification)
    except (ValueError, OSError, LookupError, TypeError):
        # The verifier's message may hold paths or user text; only the fact is reported.
        return _stopped('UNKNOWN', 'UNVERIFIED_RECORD', 'EVIDENCE')
    try:
        return apply_decisions(validate_result(result), decisions)
    except ValueError:
        return _stopped('UNKNOWN', 'READER_CONTRACT', 'EVIDENCE')


def load_cases(path, owner=None):
    """Load the expectation cases (test data, not an input schema), optionally for one owner."""
    document = json.loads(Path(path).read_text(encoding='utf-8'))
    if document.get('version') != 1:
        raise ValueError('Unsupported case file version')
    for row in document['engine']:
        if (set(row) != {'id', 'owner', 'raw_status', 'evidence', 'expect'}
                or set(row['expect']) != {'execution', 'review', 'action', 'game_ready'}
                or not isinstance(row['evidence'], dict)):
            raise ValueError(f"Malformed engine case {row.get('id')}")
    for row in document['hosts']:
        if (set(row) != {'id', 'owner', 'events', 'expect'}
                or set(row['expect']) != {'outcome', 'generate_calls', 'game_writes'}):
            raise ValueError(f"Malformed host case {row.get('id')}")
    if owner is not None:
        document = {**document, **{key: [row for row in document[key] if row['owner'] == owner]
                                   for key in ('engine', 'hosts')}}
    return document
