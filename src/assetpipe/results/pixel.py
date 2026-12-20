"""result_v1 readers for PIXEL_STATIC runs and Pixel64 agent-edit sessions.

Read-only. Approval is whatever the existing validators accept for the exact bytes on disk;
this module never writes an approval, never repairs a session and never changes a master.
"""
import json
from pathlib import Path

from ..manifests import execution
from ..paths import validate_run_manifest
from . import artifacts as selection
from .state import USAGE_REVIEWS, attach, blocked, classify

ERRORS = (ValueError, OSError, LookupError, TypeError, AttributeError, StopIteration)


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def _gate(manifest):
    """The last Pixel Gate verdict of the run; a later export or approval does not replace it."""
    steps = [row.get('status') for row in manifest.get('pipeline_steps', [])
             if isinstance(row, dict) and row.get('step') == 'pixel_gate']
    if not steps:
        return 'NOT_RUN'
    return steps[-1] if steps[-1] in ('PASS', 'FAIL') else 'NEEDS_REVIEW'


def _describe(plan, resolver):
    rows = []
    for id, role, path, usage, expected, within in plan:
        rows.append(selection.describe(id, role, path, usage, resolver=resolver, within=within,
                                       expected_sha256=expected))
    return rows


def _finish(result, plan, resolver, role, default_role):
    """Describe the planned files and attach the requested role, or stop on any mismatch.

    A plan row without a usage is a master or delivery: approved bytes when the result is
    approved, a candidate otherwise. The usage follows the classified result, never the reverse.
    """
    main = 'ADOPTED' if result['review'] == 'ADOPTED' else 'CANDIDATE'
    plan = [item[:3] + (item[3] or main,) + item[4:] for item in plan]
    if result['execution'] != 'COMPLETED':
        rows = []
        for item in plan if result['execution'] == 'FAILED' else ():
            try:
                rows += _describe([item[:3] + ('DIAGNOSTIC',) + item[4:]], resolver)
            except selection.ArtifactError:
                continue
        return attach(result, {'artifacts': rows, 'blocked_reason': None})
    try:
        rows = _describe(plan, resolver)
    except selection.ArtifactError as error:
        return blocked(result, error.code, 'INTEGRITY')
    extras = [row for row in rows if row['usage'] == 'DIAGNOSTIC']
    if result['review'] not in USAGE_REVIEWS['CANDIDATE']:
        return attach(result, {'artifacts': extras, 'blocked_reason': None})
    if default_role is None and role is None:
        return attach(result, {'artifacts': rows, 'blocked_reason': None})  # every output is a candidate
    folders = sorted({str(Path(row['path']).parent) for row in rows})
    chosen = selection.select_artifacts(rows, role or default_role, resolver=resolver, within=folders)
    if chosen['blocked_reason'] is None:
        chosen['artifacts'] += extras
    return attach(result, chosen)


def _delivery_item(record):
    delivery = record.get('delivery')
    if not delivery:
        return []
    path = Path(delivery['transparent'])
    return [('transparent', 'TRANSPARENT_DELIVERY', path, None, delivery['transparent_sha256'], [path.parent])]


def read_pixel_run(record, *, resolver, role=None):
    """Summarize one PIXEL_STATIC run_manifest.json.

    A failed run exposes its image as a diagnostic only, including older runs that still list
    the failed PNG under ``outputs``. Candidates under technical or resolution review are
    review-only. ``role`` defaults to OPAQUE_MASTER; asking for TRANSPARENT_DELIVERY on an
    approval without one blocks that request without changing the opaque master's state.
    """
    from ..pipelines.pixel_static.approval import validate_approval, validate_run
    manifest = _load(record)
    if manifest.get('output_class') != 'PIXEL_STATIC':
        raise ValueError('Not a PIXEL_STATIC run')
    record = Path(record)
    run = record.parent
    state = execution.assess(run)
    evidence = dict(state['evidence']) if state['recorded'] else {}
    raw = state['raw_status'] if state['recorded'] else manifest.get('status')
    evidence['final_gate'] = _gate(manifest)
    if raw == 'FAILED' and evidence['final_gate'] == 'NOT_RUN':
        evidence.pop('final_gate')
    try:
        validate_run_manifest(manifest, resolver)
    except ValueError:
        evidence['contained'] = False
    plan, approval = [], None
    generation = manifest.get('generation') or {}
    if raw == 'EXPORT_READY_REVIEW_REQUIRED' and evidence.get('contained') is not False:
        try:
            _, checked = validate_run(record, resolver)
        except ERRORS:
            evidence['outputs_intact'] = False
        else:
            if evidence['final_gate'] != 'FAIL':
                evidence['final_gate'] = 'PASS'  # validate_run re-ran Pixel Gate on the export just now
            approval_path = run / 'approval_record.json'
            if approval_path.exists():
                try:
                    approval = validate_approval(checked['export'], approval_path, resolver)
                    evidence['approval'] = 'VALID_FOR_ROLE'
                except ERRORS:
                    evidence['approval'] = 'INVALID'
            plan.append(('master', 'OPAQUE_MASTER', checked['export'], None, checked['export_sha256'], [run]))
            delivered = _delivery_item(approval) if approval else []
            candidate = (manifest.get('transparent_delivery') or {}).get('output')
            if not delivered and candidate:
                # Produced by the run but not part of any approval: a candidate of its own.
                delivered = [('transparent', 'TRANSPARENT_DELIVERY', candidate, 'CANDIDATE', None, [run])]
            plan += delivered
    else:
        # Before export every generated image is a candidate a person may adopt directly.
        rejected = set(generation.get('rejected_outputs') or [])
        files = list(manifest.get('outputs') or []) + sorted(rejected)
        for index, path in enumerate(dict.fromkeys(files)):
            plan.append((f'image-{index}', 'IMAGE', path, 'DIAGNOSTIC' if path in rejected else None, None, [run]))
        transparent = manifest.get('transparent_delivery') or {}
        for id, role_name, key, usage in (('transparent', 'TRANSPARENT_DELIVERY', 'output', None),
                                          ('preview', 'PREVIEW', 'preview', 'DIAGNOSTIC')):
            if transparent.get(key):
                plan.append((id, role_name, transparent[key], usage, None, [run]))
    result = classify(raw, 'PIXEL_STATIC', evidence)
    return _finish(result, plan, resolver, role, 'OPAQUE_MASTER' if any(item[1] == 'OPAQUE_MASTER' for item in plan) else None)


def read_edit_session(session, *, resolver, role=None):
    """Summarize one agent-edit session folder (``<run>/080_agent_edit/NN_fix``).

    The parent run's status is the engine status; the session contributes the edited master.
    An interrupted session is blocked as INCOMPLETE_SESSION and exposes nothing.
    """
    from ..pipelines.pixel_static import approval as approvals
    from ..pixel import agent_edit
    folder = resolver(session)
    if folder.parent.name != '080_agent_edit':
        raise ValueError('Not a Pixel64 edit session')
    run = folder.parents[1]
    manifest_path = run / 'run_manifest.json'
    manifest = _load(manifest_path)
    if manifest.get('output_class') != 'PIXEL_STATIC':
        raise ValueError('Not a Pixel64 edit session')
    raw = manifest.get('status')
    evidence = {'dispatch': 'NOT_APPLICABLE'}  # an edit session never calls a generator
    plan, incomplete = [], False
    try:
        approvals.validate_run(manifest_path, resolver)
    except ERRORS:
        evidence['source_intact'] = False
    state = agent_edit.session_state(folder, resolver)
    if state['state'] == 'INCOMPLETE_SESSION':
        incomplete = True
    elif state['state'] == 'OPEN':
        raw = 'RUNNING'  # still being edited; nothing to review yet and no liveness evidence
    else:
        report = _load(folder / 'edit_report.json')
        if report.get('status') != agent_edit.PASS:
            raw, evidence['final_gate'] = 'FAILED', 'FAIL'  # the edit produced no linked output
        else:
            try:
                _, link = agent_edit._report(folder / 'edit_report.json', resolver)
            except ERRORS:
                evidence['outputs_intact'] = False
            else:
                evidence['final_gate'] = 'PASS'
                record_path = folder / 'approval_record.json'
                if record_path.exists() and evidence.get('source_intact') is not False:
                    record = None
                    try:
                        record = _load(record_path)
                        delivery = record.get('delivery')
                        if delivery and _load(resolver(delivery['report'])).get('source_sha256') != link['output_sha256']:
                            # The transparent copy was cut from another master than the approved one.
                            evidence['delivery_source_matches'] = False
                        else:
                            approvals.validate_edited_approval(link['output'], record_path, resolver)
                            evidence['approval'] = 'VALID_FOR_ROLE'
                    except ERRORS:
                        evidence['approval'], record = 'INVALID', None
                    if evidence.get('approval') == 'VALID_FOR_ROLE':
                        plan += _delivery_item(record)
                plan.insert(0, ('master', 'OPAQUE_MASTER', link['output'], None, link['output_sha256'],
                                [folder / 'result']))
                if report.get('review_preview'):
                    plan.append(('preview', 'PREVIEW', report['review_preview'], 'DIAGNOSTIC', None, [folder / 'result']))
    result = classify(raw, 'PIXEL_STATIC', evidence)
    if incomplete:
        return blocked(result, 'INCOMPLETE_SESSION', 'EDIT_SESSION')
    return _finish(result, plan, resolver, role, 'OPAQUE_MASTER')
