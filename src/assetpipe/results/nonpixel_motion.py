"""result_v1 reader for NONPIXEL_ANIMATION runs. Read-only: every file is compared with its receipt hash."""
from pathlib import Path

from ..manifests import execution
from . import artifacts as selection
from .motion import _finish, _load
from .state import blocked, classify

BUNDLE = {'SHEET': 'SHEET', 'FRAME': 'FRAME', 'GODOT': 'GODOT', 'PHASER': 'PHASER', 'PHASER_ANIMATION': 'TIMING',
          'TIMING': 'REPORT'}  # as in the Pixel64 bundle: the Phaser animation holds the times, placement is the report
LOOK = {'REVIEW_SHEET': 'PREVIEW', 'PREVIEW_GIF': 'PREVIEW', 'CONTACT_SHEET': 'PREVIEW', 'MOTION_QA': 'REPORT',
        'MOTION_VIDEO': 'SOURCE'}


def read_nonpixel_motion(record, *, resolver, role=None):
    """Summarize one NONPIXEL_ANIMATION run_manifest.json. ``role`` is one role, a list, or None for the whole bundle.

    The sheet is the file a person adopts. The previews, the check report and the video come along as
    diagnostics; a failed run lists whatever it left."""
    manifest = _load(record)
    if manifest.get('output_class') != 'NONPIXEL_ANIMATION':
        raise ValueError('Not a nonpixel animation run')
    run = Path(record).parent
    state = execution.assess(run)
    evidence = dict(state['evidence']) if state['recorded'] else {}
    raw = state['raw_status'] if state['recorded'] else manifest.get('status')
    checks = [row.get('status') for row in manifest.get('qa_results', []) if isinstance(row, dict)]
    evidence['final_gate'] = checks[-1] if checks else 'NOT_RUN'
    receipt, path = {}, run / '020_motion/motion_receipt.json'
    if path.exists():
        try:
            receipt = _load(resolver(path))
        except ValueError:
            evidence['outputs_intact'] = False
        else:
            if any(receipt.get(key) != manifest.get(key) for key in ('project_id', 'asset_id')):
                evidence['bundle_valid'] = False
    result = classify(raw, 'NONPIXEL_ANIMATION', evidence)
    if result['execution'] not in ('COMPLETED', 'FAILED'):
        return result
    completed = result['execution'] == 'COMPLETED'
    plan, looks = [], []
    for index, row in enumerate(receipt.get('artifacts') or []):
        kind = row.get('role')
        if completed and kind in BUNDLE:
            plan.append((f'{kind.lower()}-{index:02d}', BUNDLE[kind], row['path'], row['sha256']))
        elif kind in LOOK:
            # A video cut again belongs to an earlier run; its hash is in the receipt.
            within = [run, Path(row['path']).parent] if kind == 'MOTION_VIDEO' else [run]
            try:
                looks.append(selection.describe(f'{kind.lower()}-{index:02d}', LOOK[kind], row['path'], 'DIAGNOSTIC',
                                                resolver=resolver, within=within, expected_sha256=row.get('sha256')))
            except (selection.ArtifactError, LookupError, TypeError) as error:
                if completed and kind != 'MOTION_VIDEO':
                    return blocked(result, getattr(error, 'code', 'INVALID_ARTIFACT'), 'INTEGRITY')
    action = (receipt.get('settings') or {}).get('action')
    result = _finish(result, plan, resolver, role, f"{manifest.get('asset_id')}:{action}", [run])
    if result['blocked_reason'] is None or not completed:
        result = {**result, 'artifacts': result['artifacts'] + looks}
    return result
