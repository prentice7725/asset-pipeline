"""Run-local execution record: what this process observed, in order, for one run folder.

The record sits next to run_manifest.json and never replaces it or any reservation. It is
created exclusively once per run folder, then republished whole after each observed event:

    LOCAL_STARTED -> DISPATCH_IMMINENT -> ACCEPTED -> OUTPUTS_SECURED -> FINAL_QA -> FINISHED

DISPATCH_IMMINENT only says provider code is about to run; it is never evidence that a queue
accepted the request. ``assess`` reads the record back without submitting, cancelling or
reserving anything, and never turns a missing answer into "failed" or "not sent".
"""
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from . import now, write, write_new

FILE = 'execution.json'
EVENTS = ('LOCAL_STARTED', 'DISPATCH_IMMINENT', 'ACCEPTED', 'OUTPUTS_SECURED', 'FINAL_QA', 'FINISHED')
IN_FLIGHT = ('STARTING', 'RUNNING', 'QUEUE_STARTED', 'QUEUED')
FAILURES = ('FAILED', 'BLOCKED', 'UNAVAILABLE')
_active = {}


def process_identity(pid=None):
    """Return ``{'pid', 'created'}``. ``created`` is an OS creation token, or None if unknown.

    A PID alone is reused by the OS; only a matching creation token identifies a process.
    """
    pid = os.getpid() if pid is None else pid
    created = None
    try:
        if sys.platform == 'win32':
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                try:
                    times = [wintypes.FILETIME() for _ in range(4)]
                    if kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                        exited = wintypes.DWORD()
                        kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
                        # 259 == STILL_ACTIVE; an exited process can still be opened while handles remain.
                        if kernel.GetExitCodeProcess(handle, ctypes.byref(exited)) and exited.value == 259:
                            created = f'{(times[0].dwHighDateTime << 32) | times[0].dwLowDateTime}'
                finally:
                    kernel.CloseHandle(handle)
        else:
            stat = Path(f'/proc/{pid}/stat').read_text(encoding='utf-8')
            created = stat.rsplit(')', 1)[1].split()[19]  # starttime, field 22
    except (OSError, IndexError, ValueError, AttributeError):
        created = None
    return {'pid': pid, 'created': created}


def _key(directory):
    return str(Path(directory).resolve())


class ExecutionRecord:
    def __init__(self, path, document):
        self.path, self.document = path, document

    @classmethod
    def start(cls, directory, *, references=None):
        """Create the record exclusively; a second entry into the same run folder is refused."""
        document = {'schema_version': 1, 'execution_id': uuid4().hex, 'process': process_identity(),
                    'references': dict(references or {}),
                    'events': [{'event': 'LOCAL_STARTED', 'at': now()}],
                    'first_error': None, 'secondary_errors': []}
        record = cls(Path(directory) / FILE, document)
        write_new(record.path, document)  # FileExistsError if another execution already entered
        _active[_key(directory)] = record
        return record

    def _publish(self):
        write(self.path, self.document)

    def reference(self, name, value):
        """Point at an existing authority record (reservation, receipt). It is never copied."""
        self.document['references'][name] = value
        self._publish()

    def mark(self, event, **facts):
        """Append one observed fact. Events only move forward; ACCEPTED may be absent."""
        seen = [row['event'] for row in self.document['events']]
        if event not in EVENTS or EVENTS.index(event) <= EVENTS.index(seen[-1]):
            raise ValueError(f'Execution event {event} cannot follow {seen[-1]}')
        self.document['events'].append({'event': event, 'at': now(), **facts})
        self._publish()

    def error(self, code, kind=None):
        """Keep the first error as the cause; later ones are recorded as secondary."""
        entry = {'code': code, 'type': kind}
        if self.document['first_error'] is None:
            self.document['first_error'] = entry
        else:
            self.document['secondary_errors'].append(entry)
        self._publish()

    def finish(self, status, **facts):
        try:
            self.mark('FINISHED', status=status, **facts)
        finally:
            _active.pop(_key(self.path.parent), None)


def active(directory):
    """The record this process opened for ``directory`` and has not finished, if any."""
    return _active.get(_key(directory))


def _json(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _valid(record):
    events = record.get('events')
    return (isinstance(record.get('execution_id'), str) and isinstance(record.get('process'), dict)
            and isinstance(events, list) and events
            and all(isinstance(row, dict) and row.get('event') in EVENTS for row in events)
            and events[0]['event'] == 'LOCAL_STARTED')


def assess(directory, *, identity=process_identity, history=None):
    """Read one run folder and return ``{'recorded', 'raw_status', 'evidence'}`` for ``classify``.

    Read-only. ``history`` is an optional lookup taking a confirmed prompt id and returning
    FOUND, EMPTY or UNREACHABLE; its answer is reported and never decides success or failure.
    ``recorded`` is False for runs made before this record existed.
    """
    directory = Path(directory)
    if not (directory / FILE).exists():
        return {'recorded': False, 'raw_status': None, 'evidence': {}}
    record = _json(directory / FILE)
    if record is None or not _valid(record):
        return {'recorded': True, 'raw_status': None, 'evidence': {'execution_record': 'UNREADABLE'}}
    events = {row['event']: row for row in record['events']}
    manifest = _json(directory / 'run_manifest.json')
    status = manifest.get('status') if manifest else None
    status = status if isinstance(status, str) else None

    prompt_id = events.get('ACCEPTED', {}).get('prompt_id')
    if not isinstance(prompt_id, str) or not prompt_id:
        # The older runner writes its own record right after the queue accepts the prompt.
        generation = _json(directory / '010_generation' / 'generation.json') or {}
        prompt_id = generation.get('prompt_id') if isinstance(generation.get('prompt_id'), str) else None
        prompt_id = prompt_id or None
    if prompt_id:
        dispatch = 'CONFIRMED'
    elif 'DISPATCH_IMMINENT' in events:
        dispatch = 'ATTEMPTED'
    else:
        dispatch = 'NOT_SENT'
    evidence = {'dispatch': dispatch, 'prompt_id': prompt_id, 'live': False,
                'execution_id': record['execution_id'],
                'secondary_errors': [row.get('code') for row in record.get('secondary_errors') or []
                                     if isinstance(row, dict)]}
    first = record.get('first_error')
    if isinstance(first, dict) and first.get('code'):
        evidence['original_error'] = first['code']

    finished = events.get('FINISHED')
    closed = bool(manifest and isinstance(manifest.get('timestamps'), dict)
                  and manifest['timestamps'].get('finished'))
    if status is not None and status not in IN_FLIGHT and closed:
        raw = status  # a complete local final record outranks everything else
    elif finished is not None and finished.get('status') in FAILURES:
        raw = finished['status']  # the failure was observed but the manifest was not republished
    elif finished is not None:
        raw = None  # ended without a verifiable final record
    elif manifest is None:
        raw = None  # partial or missing manifest
    else:
        raw = 'RUNNING'
        current = identity(record['process'].get('pid'))
        created = record['process'].get('created')
        evidence['live'] = bool(created) and current.get('created') == created
    if history is not None and prompt_id and raw in (None, 'RUNNING') and not evidence['live']:
        answer = history(prompt_id)
        evidence['remote_history'] = answer if answer in ('FOUND', 'EMPTY', 'UNREACHABLE') else 'UNREACHABLE'
    return {'recorded': True, 'raw_status': raw, 'evidence': evidence}
