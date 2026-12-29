"""result_v1 reader for MODEL_3D runs. Read-only: every file is compared with its receipt hash."""
import json
from pathlib import Path

from ..manifests import execution
from . import artifacts as selection
from .state import attach, blocked, classify

ROLES = {'MODEL_GLB': 'MODEL_GLB', 'REVIEW_SHEET': 'PREVIEW', 'MODEL_SOURCE_GLB': 'MODEL_SOURCE', 'MODEL_BAKED_GLB': 'MODEL_BAKED', 'MODEL_QA': 'REPORT'}


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def read_model_run(record, *, resolver, role=None):
    """Summarize one MODEL_3D run_manifest.json. ``role`` defaults to MODEL_GLB, the file a person adopts.

    The review sheet, the source model and the QA report come along as diagnostics. A failed run
    lists whatever it left, also as diagnostics, so that a person can see why it failed."""
    manifest = _load(record)
    if manifest.get('output_class') != 'MODEL_3D':
        raise ValueError('Not a 3D model run')
    run = Path(record).parent
    state = execution.assess(run)
    evidence = dict(state['evidence']) if state['recorded'] else {}
    raw = state['raw_status'] if state['recorded'] else manifest.get('status')
    statuses = [row.get('status') for row in manifest.get('qa_results', []) if isinstance(row, dict)]
    evidence['final_gate'] = 'FAIL' if 'FAIL' in statuses else 'PASS' if 'PASS' in statuses else 'NOT_RUN'
    receipt, path = {}, run / '020_model/model_receipt.json'
    if path.exists():
        try:
            receipt = _load(resolver(path))
        except ValueError:
            evidence['outputs_intact'] = False
        else:
            if any(receipt.get(key) != manifest.get(key) for key in ('project_id', 'asset_id')):
                evidence['bundle_valid'] = False
    result = classify(raw, 'MODEL_3D', evidence)
    if result['execution'] not in ('COMPLETED', 'FAILED'):
        return result
    items, completed = [], result['execution'] == 'COMPLETED'
    for index, row in enumerate(receipt.get('artifacts') or []):
        name = ROLES.get(row.get('role'))
        if name is None:
            continue
        usage = 'CANDIDATE' if completed and name == 'MODEL_GLB' else 'DIAGNOSTIC'
        try:
            items.append(selection.describe(f'{name.lower()}-{index}', name, row['path'], usage, resolver=resolver,
                                            within=[run], expected_sha256=row.get('sha256')))
        except (selection.ArtifactError, LookupError, TypeError) as error:
            if completed:
                return blocked(result, getattr(error, 'code', 'INVALID_ARTIFACT'), 'INTEGRITY')
    if not completed:
        return attach(result, {'artifacts': items, 'blocked_reason': None})
    chosen = selection.select_artifacts(items, role or 'MODEL_GLB', resolver=resolver, within=[run])
    if chosen['blocked_reason'] is None:
        chosen['artifacts'] += [row for row in items if row['usage'] == 'DIAGNOSTIC']
    return attach(result, chosen)
