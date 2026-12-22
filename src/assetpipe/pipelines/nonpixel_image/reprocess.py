"""Convert the preserved source images of a finished run again, as a new logged run. No generation."""
import hashlib
import json
import shutil
from pathlib import Path

from ...brief import validate
from ...manifests import now, write
from ...manifests.execution import ExecutionRecord
from ...paths import resolve_path, validate_run_manifest
from ...portrait_delivery import ENCLOSED_GAP_OPTION, MASK, preflight, profile
from . import deliver


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def plan(manifest_path, root, *, clean_enclosed_hair_gaps=False, resolver=None):
    """Read and check the earlier run. Raises ValueError before any folder is made."""
    path = resolve_path(manifest_path, resolver)
    parent = json.loads(path.read_text(encoding='utf-8'))
    validate_run_manifest(parent, resolver)
    if parent.get('output_class') != 'NONPIXEL_IMAGE':
        raise ValueError('REPROCESS_UNSUPPORTED: only NONPIXEL_IMAGE runs have a transparent delivery')
    if parent.get('status') == 'RUNNING':
        raise ValueError('REPROCESS_RUN_NOT_FINISHED: wait for the run to end')
    sources = (parent.get('generation') or {}).get('raw_outputs') or []
    if not sources:
        raise ValueError('REPROCESS_NO_SOURCE: the run kept no source image for a local delivery')
    brief = validate(parent['asset_brief'])
    # Today's configuration decides the model and parameters, exactly as for a new run.
    delivery = profile(brief, root, parent['workflow']['id'])
    if not delivery or delivery.get('operation') != MASK:
        raise ValueError('REPROCESS_NO_PROFILE: this brief has no transparent delivery in the current configuration')
    if clean_enclosed_hair_gaps:
        delivery = {**delivery, ENCLOSED_GAP_OPTION: True}
    preflight(delivery)
    recorded = {row['source']: row['source_sha256'] for row in parent.get('portrait_delivery') or []}
    rows = []
    for value in sources:
        source = resolve_path(value, resolver)
        if not source.is_relative_to(path.parent):
            raise ValueError('REPROCESS_SOURCE_OUTSIDE_RUN: source image must be inside its run folder')
        digest = _sha256(source)
        if recorded.get(value, digest) != digest:
            raise ValueError('REPROCESS_SOURCE_CHANGED: source does not match the recorded hash')
        # A run that failed during delivery never recorded the hash; say so instead of implying a match.
        rows.append({'path': str(source), 'sha256': digest, 'hash_check': 'MATCHED' if value in recorded else 'MEASURED_NOW'})
    return {'manifest': path, 'parent': parent, 'brief': brief, 'delivery': delivery, 'sources': rows}


def reprocess_run(manifest_path, root, output, *, clean_enclosed_hair_gaps=False, resolver=None):
    """Write a new run at ``output``; the earlier run and its records are only read."""
    root = Path(root).resolve()
    work = plan(manifest_path, root, clean_enclosed_hair_gaps=clean_enclosed_hair_gaps, resolver=resolver)
    parent, brief = work['parent'], work['brief']
    directory = resolve_path(output, resolver, strict=False)
    if directory.is_relative_to(work['manifest'].parent):
        raise ValueError('REPROCESS_OUTPUT_INSIDE_SOURCE: output must be a separate folder')
    directory.mkdir(parents=True, exist_ok=False)
    record = ExecutionRecord.start(directory)
    path = directory / 'run_manifest.json'
    generation = {'mode': 'REPROCESS', **{key: parent['generation'][key] for key in ('seed', 'compiled_prompt')
                                         if key in parent['generation']}}
    manifest = {'schema_version': 1, 'project_id': parent.get('project_id', 'default'), 'asset_id': parent['asset_id'],
                'input_type': parent['input_type'], 'asset_brief': brief, 'output_class': parent['output_class'],
                'workflow': parent['workflow'], 'generation': generation,
                'reprocess_of': {'manifest': str(work['manifest']), 'manifest_sha256': _sha256(work['manifest']),
                                 'sources': work['sources'], ENCLOSED_GAP_OPTION: clean_enclosed_hair_gaps},
                'pipeline_steps': [], 'qa_results': [], 'outputs': [], 'timestamps': {'started': now()},
                'status': 'RUNNING', 'game_ready': False}
    for key in ('style_selection', 'exclusion_review'):
        if key in parent:
            manifest[key] = parent[key]
    error = None
    try:
        write(path, manifest)
        copies = []
        (directory / '010_source').mkdir()
        for row in work['sources']:
            copy = directory / '010_source' / Path(row['path']).name
            shutil.copyfile(row['path'], copy)
            if _sha256(copy) != row['sha256']:
                raise ValueError('REPROCESS_SOURCE_CHANGED: source changed while it was copied')
            copies.append(copy)
        manifest['pipeline_steps'].append({'step': 'reprocess_source_copy', 'status': 'PASS'})
        deliver(copies, brief, work['delivery'], directory, manifest,
                external_engine=parent['workflow'].get('engine', 'comfyui') != 'comfyui')
        record.mark('OUTPUTS_SECURED', outputs=len(manifest['outputs']), rejected=0)
        record.mark('FINAL_QA', status=manifest['status'])
    except Exception as exc:
        error = exc
        manifest.update(status='FAILED', error=str(exc))
        record.error('EXECUTION_FAILED', type(exc).__name__)
    manifest['timestamps']['finished'] = now()
    write(path, manifest)
    record.finish(manifest['status'], manifest_written=True)
    if error is not None:
        raise error
    return path
