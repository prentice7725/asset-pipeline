"""result_v1 reader for Pixel64 animation builds.

Read-only. The reader re-reads the delivered files instead of trusting the manifest that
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
