"""result_v1 readers for Factory motion jobs and Pixel64 animation builds.

Read-only. Both readers re-read the delivered files instead of trusting the manifest that
wrote them: frame order and count, selected indices, pivot, tag, timing, loop, sheet bounds
and hashes. Review exports are not a game import: no Godot load or Phaser playback evidence
is recorded by the engine, so target import stays NOT_RUN and ``game_ready`` stays false.
"""
import json
from pathlib import Path

from . import artifacts as selection
from .state import attach, blocked, classify

ERRORS = (ValueError, OSError, LookupError, TypeError, AttributeError)
BUNDLE = ('SHEET', 'GODOT', 'PHASER', 'TIMING', 'REPORT')
ENGINE_IMPORT = 'NOT_RUN'
# Engine file -> role. The Phaser animation file carries the frame order, times and repeat.
_ENGINE_ROLES = (('sheet', 'SHEET', 'SHEET'), ('godot', 'GODOT', 'GODOT'), ('phaser', 'PHASER', 'PHASER'),
                 ('timing', 'TIMING', 'PHASER_ANIMATION'), ('placement', 'REPORT', 'TIMING'))


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def _finish(result, plan, resolver, role, bundle_id, within):
    """Attach the requested role or bundle. ``plan`` rows are (id, role, path, expected_sha256)."""
    if result['execution'] != 'COMPLETED' or result['review'] not in ('HUMAN_REQUIRED', 'APPROVED_FOR_SCOPE'):
        return attach(result, {'artifacts': [], 'blocked_reason': None})
    usage = 'APPROVED_FOR_SCOPE' if result['review'] == 'APPROVED_FOR_SCOPE' else 'CANDIDATE'
    try:
        rows = [selection.describe(id, name, path, usage, resolver=resolver, within=within,
                                   bundle_id=bundle_id, expected_sha256=expected)
                for id, name, path, expected in plan]
    except selection.ArtifactError as error:
        return blocked(result, error.code, 'INTEGRITY')
    if role is None:
        roles = [name for name in ('FRAME',) + BUNDLE if any(row['role'] == name for row in rows)]
        chosen = selection.select_artifacts(rows, roles, resolver=resolver, within=within, bundle_id=bundle_id)
    elif isinstance(role, str):
        chosen = selection.select_artifacts(rows, role, resolver=resolver, within=within)
    else:
        chosen = selection.select_artifacts(rows, role, resolver=resolver, within=within, bundle_id=bundle_id)
    return attach(result, chosen)


def _engine_plan(files):
    return [(id, role, files[key], None) for id, role, key in _ENGINE_ROLES]


def read_motion64(record, *, resolver, role=None):
    """Summarize one Pixel64 ``animation_manifest.json`` (walk, idle or attack).

    walk and idle must loop and attack must play once in the files actually exported; the
    opposite is a failed final gate. Any other disagreement between the files and the manifest
    blocks the bundle. A valid ``animation_approval.json`` is the only source of approval.
    ``role`` is one role, a list of roles, or None for the whole bundle.
    """
    from ..pipelines.pixel_static.approval import validate_static_master_approval
    from ..pixel import motion64
    manifest = _load(record)
    if manifest.get('kind') != 'PIXEL64_MOTION_ANIMATION':
        raise ValueError('Not a Pixel64 animation build')
    run = resolver(Path(record).parent)
    raw = manifest.get('status')
    evidence = {'dispatch': 'NOT_APPLICABLE', 'engine_import': ENGINE_IMPORT}  # the build calls no generator
    plan = []
    if raw == 'EXPORT_READY_REVIEW_REQUIRED':
        steps = manifest.get('steps') or []
        gate = 'PASS' if steps and all(step.get('status') == 'PASS' for step in steps) else 'FAIL'
        try:
            master, approval = resolver(manifest['master']), resolver(manifest['approval_record'])
            if (motion64._sha(master) != manifest['master_sha256']
                    or motion64._sha(approval) != manifest['approval_record_sha256']):
                raise ValueError('changed')
            validate_static_master_approval(master, approval, resolver)
        except ERRORS:
            evidence['source_intact'] = False
        try:
            seen = motion64.inspect_animation(run)
        except ERRORS:
            evidence['outputs_intact'] = False
        else:
            problems = set(seen['problems'])
            if problems & {'FRAME_HASH', 'ENGINE_FILES'}:
                evidence['outputs_intact'] = False
            if problems - {'FRAME_HASH', 'ENGINE_FILES', 'LOOP_RULE'}:
                evidence['bundle_valid'] = False
            if 'LOOP_RULE' in problems:
                gate = 'FAIL'
            if not problems:
                plan = [(f'frame-{i:04d}', 'FRAME', path, None) for i, path in enumerate(seen['frames'])]
                plan += _engine_plan(seen['engine']['files'])
        evidence['final_gate'] = gate
        if (run / 'animation_approval.json').exists():
            try:
                motion64.validate_animation_approval(run)
                evidence['approval'] = 'VALID_FOR_ROLE'
            except ERRORS:
                evidence['approval'] = 'INVALID'
    result = classify(raw, 'PIXEL_ANIMATION', evidence)
    return _finish(result, plan, resolver, role, f"{manifest.get('asset_id')}:{manifest.get('action')}", [run])


def read_motion_job(record, *, resolver, root=None, plan_sha256=None, role=None):
    """Summarize one Factory ``factory_motion.json`` receipt.

    The receipt is checked with the existing ``inspect_job`` against its own current hash; a
    run that ``inspect_job`` rejects stays blocked. ``plan_sha256`` (optional) is the plan the
    caller expects; it is compared with the plan stored in the receipt and is a different value
    from the receipt hash. The engine exports are then re-read from disk.
    """
    from ..factory.motion import inspect_job
    from ..factory.provenance import fingerprint
    from ..motion.exports import read_engine_resources
    receipt = _load(record)
    if receipt.get('kind') != 'FACTORY_MOTION_RECEIPT':
        raise ValueError('Not a Factory motion receipt')
    record = resolver(record)
    run = record.parent
    root = Path(root) if root is not None else resolver.base
    raw = receipt.get('status')
    requests = receipt.get('generation_requests')
    evidence = {'engine_import': ENGINE_IMPORT,
                'dispatch': 'NOT_SENT' if requests == 0 else 'CONFIRMED' if isinstance(requests, int) and requests > 0
                else 'ATTEMPTED' if receipt.get('generation_receipt') else 'UNKNOWN'}
    if raw == 'STARTED':
        raw = 'RUNNING'  # the receipt's only in-flight state; nothing proves the process is alive
    plan, bundle_id = [], None
    mismatch = False
    if raw == 'CANDIDATE_REVIEW_REQUIRED':
        if plan_sha256 is not None and (receipt.get('plan') or {}).get('plan_sha256') != plan_sha256:
            mismatch = True
        try:
            inspect_job(run, fingerprint(record), root, allowed_roots=resolver.roots)
        except ERRORS as error:
            code = str(error)
            if 'SOURCE_CHANGED' in code or 'HISTORY_CHANGED' in code:
                evidence['source_intact'] = False
            elif 'OUTPUT_CHANGED' in code:
                evidence['outputs_intact'] = False
            else:
                evidence['bundle_valid'] = False
        else:
            try:
                request = _load(receipt['plan']['source_plan']['request']['path'])
                action, asset_id = request['motion']['action'], request['asset_id']
                engine = read_engine_resources(run / 'exports', action=action, asset_id=asset_id)
                atlas = _load(run / 'candidate/atlas.json')
                if (engine['rects'] != [row['rect'] for row in atlas['frames']]
                        or engine['source_frame_indices'] != [row['original_source_frame_index'] for row in atlas['frames']]
                        or engine['pivot'] != atlas['frames'][0]['pivot'] or engine['loop'] is not True
                        or fingerprint(run / 'exports/sprites.png') != fingerprint(run / 'candidate/sprites.png')):
                    raise ValueError('exports differ from the candidate atlas')
            except ERRORS:
                evidence['bundle_valid'] = False
            else:
                plan, bundle_id = _engine_plan(engine['files']), f'{asset_id}:{action}'
    result = classify(raw, 'NONPIXEL_ANIMATION', evidence)
    if mismatch and result['execution'] == 'COMPLETED':
        return blocked(result, 'HASH_MISMATCH', 'PLAN')
    return _finish(result, plan, resolver, role, bundle_id, [run])
