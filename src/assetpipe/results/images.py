"""result_v1 readers for NONPIXEL_IMAGE runs and reference-edit (variant) receipts.

Read-only: each reader re-reads the files a record names and compares them with the hashes the
record already holds. A hash that was never recorded is reported as a current measurement.
"""
import json
from pathlib import Path

from ..factory.provenance import fingerprint
from ..manifests import execution
from ..paths import validate_run_manifest
from . import artifacts as selection
from .state import USAGE_REVIEWS, attach, blocked, classify

MASK = 'LOCAL_MASK_UNIFORM_CONTAIN'


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def _gate(manifest):
    statuses = [row.get('status') for row in manifest.get('qa_results', []) if isinstance(row, dict)]
    if 'FAIL' in statuses:
        return 'FAIL'
    return 'PASS' if statuses and all(status == 'PASS' for status in statuses) else 'NOT_RUN'


def _rows(manifest, run, resolver, usage):
    """Describe every file the manifest names, by role. Returns (rows, failure code or None)."""
    generation = manifest.get('generation') or {}
    recorded = {row['path']: row['sha256'] for row in manifest.get('qa_results', [])
                if isinstance(row, dict) and row.get('sha256') and row.get('path')}
    deliveries = manifest.get('portrait_delivery') or []
    outputs = list(manifest.get('outputs') or [])
    plan = []
    for index, path in enumerate(outputs):
        record = deliveries[index] if index < len(deliveries) else None
        if deliveries and record is None:
            return [], 'OUTPUT_DAMAGED'
        if record is not None:
            transparent = record.get('operation') == MASK
            plan.append((f'source-{index}', 'SOURCE', record['source'], 'REVIEW_ONLY', record['source_sha256']))
            plan.append((f'delivery-{index}', 'TRANSPARENT_DELIVERY' if transparent else 'IMAGE', path, usage,
                         record['output_sha256']))
        else:
            plan.append((f'image-{index}', 'IMAGE', path, usage, recorded.get(path)))
    for index, path in enumerate(generation.get('rejected_outputs') or []):
        plan.append((f'rejected-{index}', 'IMAGE', path, 'DIAGNOSTIC', recorded.get(path)))
    if not outputs:
        for index, path in enumerate(generation.get('raw_outputs') or []):
            plan.append((f'raw-{index}', 'SOURCE', path, 'DIAGNOSTIC', None))
    rows = []
    for id, role, path, row_usage, expected in plan:
        try:
            rows.append(selection.describe(id, role, path, row_usage, resolver=resolver, within=[run],
                                           expected_sha256=expected))
        except selection.ArtifactError as error:
            if row_usage == 'DIAGNOSTIC':
                continue  # a missing diagnostic file does not change the recorded failure
            return [], error.code
    return rows, None


def read_static_run(record, *, resolver, role=None, artifact_id=None):
    """Summarize one NONPIXEL_IMAGE run_manifest.json.

    ``role`` defaults to TRANSPARENT_DELIVERY for a mask delivery and IMAGE otherwise; two files
    in the requested role need ``artifact_id``. The opaque source of a delivery is review-only.
    """
    manifest = _load(record)
    if manifest.get('output_class') != 'NONPIXEL_IMAGE':
        raise ValueError('Not a NONPIXEL_IMAGE run')
    run = Path(record).parent
    state = execution.assess(run)
    evidence = dict(state['evidence']) if state['recorded'] else {}
    raw = state['raw_status'] if state['recorded'] else manifest.get('status')
    evidence['final_gate'] = _gate(manifest)
    try:
        validate_run_manifest(manifest, resolver)
    except ValueError:
        evidence['contained'] = False
    result = classify(raw, 'NONPIXEL_IMAGE', evidence)
    candidate = result['execution'] == 'COMPLETED' and result['review'] in USAGE_REVIEWS['CANDIDATE']
    rows, failure = _rows(manifest, run, resolver, 'CANDIDATE' if candidate else 'DIAGNOSTIC')
    if result['execution'] != 'COMPLETED':
        diagnostics = [row for row in rows if row['usage'] == 'DIAGNOSTIC']
        return attach(result, {'artifacts': diagnostics, 'blocked_reason': None})
    if evidence['final_gate'] == 'NOT_RUN':
        # No passing QA record: a review status alone never makes a file a candidate.
        return blocked(result, 'MISSING_EVIDENCE', 'EVIDENCE')
    if failure is not None:
        stage = 'INTEGRITY' if failure in ('HASH_MISMATCH', 'SIZE_MISMATCH', 'OUTSIDE_ROOT', 'OUTSIDE_RUN',
                                           'MISSING_FILE', 'OUTPUT_DAMAGED') else 'ARTIFACT_SELECTION'
        return blocked(result, failure, stage)
    if not candidate:
        review = [row for row in rows if row['usage'] == 'REVIEW_ONLY']
        return attach(result, {'artifacts': review, 'blocked_reason': None})
    if role is None:
        role = 'TRANSPARENT_DELIVERY' if any(row['role'] == 'TRANSPARENT_DELIVERY' for row in rows) else 'IMAGE'
    chosen = selection.select_artifacts(rows, role, resolver=resolver, within=[run], artifact_id=artifact_id)
    if chosen['blocked_reason'] is None:
        # The source a delivery was cut from travels with it for review, never as a candidate.
        suffix = chosen['artifacts'][0]['id'].rsplit('-', 1)[-1]
        chosen['artifacts'] += [row for row in rows if row['id'] == f'source-{suffix}'
                                and chosen['artifacts'][0]['id'].startswith('delivery-')]
    return attach(result, chosen)


def read_variant(record, *, resolver):
    """Summarize one reference-edit receipt (variant.json) against its parent and its run."""
    receipt = _load(record)
    if receipt.get('type') != 'IDENTITY_VARIANT_RECEIPT':
        raise ValueError('Not a reference-edit receipt')
    plan = receipt['plan']
    evidence = {'final_gate': 'NOT_RUN', 'dispatch': 'NOT_SENT' if receipt.get('status') == 'RESERVED' else 'ATTEMPTED'}
    parent = {'manifest': (plan['parent']['manifest_path'], plan['parent']['manifest_sha256']),
              'image': (plan['base_image']['path'], plan['base_image']['sha256'])}
    for path, expected in parent.values():
        try:
            if fingerprint(resolver(path)) != expected:
                evidence['parent_hash_matches'] = False
        except ValueError:
            evidence['contained'] = False
        except OSError:
            evidence['parent_hash_matches'] = False
    run = Path(record).parent / 'run'
    rows = []
    if receipt.get('status') == 'CANDIDATE_REVIEW_REQUIRED':
        try:
            manifest_path = resolver(receipt['manifest_path'])
            if manifest_path != resolver(run / 'run_manifest.json') or fingerprint(manifest_path) != receipt['manifest_sha256']:
                evidence['outputs_intact'] = False
            else:
                manifest = _load(manifest_path)
                evidence['final_gate'] = _gate(manifest)
                state = execution.assess(run)
                if state['recorded']:
                    evidence['dispatch'] = state['evidence']['dispatch']
            for index, row in enumerate(receipt.get('artifacts') or []):
                rows.append(selection.describe(f'image-{index}', 'IMAGE', row['path'], 'CANDIDATE',
                                               resolver=resolver, within=[run], expected_sha256=row['sha256']))
            if not rows:
                evidence['outputs_intact'] = False
        except selection.ArtifactError as error:
            evidence['contained' if error.code in ('OUTSIDE_ROOT', 'OUTSIDE_RUN') else 'outputs_intact'] = False
        except ValueError:
            evidence['contained'] = False
        except OSError:
            evidence['outputs_intact'] = False
    result = classify(receipt.get('status'), 'NONPIXEL_IMAGE', evidence)
    if result['execution'] != 'COMPLETED':
        return result
    chosen = selection.select_artifacts(rows, 'IMAGE', resolver=resolver, within=[run])
    if chosen['blocked_reason'] is None:
        base = selection.describe('base', 'SOURCE', parent['image'][0], 'REVIEW_ONLY', resolver=resolver,
                                  within=[Path(parent['manifest'][0]).parent], expected_sha256=parent['image'][1])
        chosen['artifacts'].append(base)
    return attach(result, chosen)
