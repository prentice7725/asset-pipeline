"""Local background removal without generation, as a new logged run.

``reprocess_run`` converts the source images a finished run kept; ``import_image`` converts one image that
was made outside the pipeline."""
import hashlib
import json
import shutil
from pathlib import Path

from PIL import Image

from ...brief import make, validate
from ...manifests import now, write
from ...manifests.execution import ExecutionRecord
from ...paths import resolve_path, validate_run_manifest
from ...portrait_delivery import ENCLOSED_GAP_OPTION, MASK, default_profile, preflight, profile
from ...styles.project import project_sot
from . import deliver

# Recorded as the workflow of an imported image: nothing in the registry made it.
EXTERNAL = 'external_image'
IMPORT_FORMATS = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp'}


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _has_contract(brief, root):
    try:
        return bool(project_sot(brief, root)[0])
    except ValueError:
        return True  # The project has a contract and this asset type is not in it.


def _delivery(brief, root, workflow_id, clean_enclosed_hair_gaps):
    """Today's configuration decides the model and parameters, exactly as for a new run."""
    if workflow_id == EXTERNAL:
        # A registered project contract names the workflow its images come from; an import cannot meet it.
        delivery = None if _has_contract(brief, root) else default_profile(brief, root, EXTERNAL, {'capabilities': {}})
    else:
        delivery = profile(brief, root, workflow_id)
    if not delivery or delivery.get('operation') != MASK:
        return None
    if clean_enclosed_hair_gaps:
        delivery = {**delivery, ENCLOSED_GAP_OPTION: True}
    preflight(delivery)
    return delivery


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
    delivery = _delivery(brief, root, parent['workflow']['id'], clean_enclosed_hair_gaps)
    if not delivery:
        raise ValueError('REPROCESS_NO_PROFILE: this brief has no transparent delivery in the current configuration')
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
    generation = {'mode': 'REPROCESS', **{key: parent['generation'][key] for key in ('seed', 'compiled_prompt')
                                         if key in parent['generation']}}
    manifest = {'schema_version': 1, 'project_id': parent.get('project_id', 'default'), 'asset_id': parent['asset_id'],
                'input_type': parent['input_type'], 'asset_brief': brief, 'output_class': parent['output_class'],
                'workflow': parent['workflow'], 'generation': generation,
                'reprocess_of': {'manifest': str(work['manifest']), 'manifest_sha256': _sha256(work['manifest']),
                                 'sources': work['sources'], ENCLOSED_GAP_OPTION: clean_enclosed_hair_gaps}}
    for key in ('style_selection', 'exclusion_review'):
        if key in parent:
            manifest[key] = parent[key]
    copies = [(row, directory / '010_source' / Path(row['path']).name) for row in work['sources']]
    return _convert(directory, manifest, brief, work['delivery'], copies, step='reprocess_source_copy',
                    changed='REPROCESS_SOURCE_CHANGED', external_engine=parent['workflow'].get('engine', 'comfyui') != 'comfyui')


def plan_import(image_path, root, *, asset_id, resolution, project_id='default', asset_type='character',
                max_file_kb=None, clean_enclosed_hair_gaps=False, resolver=None):
    """Read and check an image made elsewhere. Raises ValueError before any folder is made."""
    source = resolve_path(image_path, resolver)
    if not source.is_file():
        raise ValueError('IMPORT_NO_SOURCE: expected an image file')
    try:
        with Image.open(source) as image:
            image.load()
            kind, size = image.format, list(image.size)
            clear = image.convert('RGBA').getchannel('A').getextrema()[0] < 255
    except OSError as exc:
        raise ValueError('IMPORT_UNREADABLE: the file is not a readable image') from exc
    if kind not in IMPORT_FORMATS:
        raise ValueError(f'IMPORT_FORMAT_UNSUPPORTED: {kind}; use {", ".join(IMPORT_FORMATS)}')
    if clear:
        raise ValueError('IMPORT_ALREADY_TRANSPARENT: the image has transparent pixels; this only removes an opaque backdrop')
    brief = make(asset_id=asset_id, output_class='NONPIXEL_IMAGE', reference=source)
    brief['constraints'].update(resolution=list(resolution), transparency=True, max_file_kb=max_file_kb)
    brief.update(project_id=project_id, asset_type=asset_type)
    brief['unspecified_elements'].remove('resolution')
    validate(brief)
    delivery = _delivery(brief, root, EXTERNAL, clean_enclosed_hair_gaps)
    if not delivery:
        raise ValueError('IMPORT_NO_PROFILE: the project has its own Visual SOT contract, or this configuration has no local delivery')
    return {'brief': brief, 'delivery': delivery, 'suffix': IMPORT_FORMATS[kind],
            'source': {'path': str(source), 'sha256': _sha256(source), 'format': kind, 'size': size}}


def import_image(image_path, root, output, *, clean_enclosed_hair_gaps=False, resolver=None, **request):
    """Write a new run at ``output`` from an image made outside the pipeline; the image itself is only read."""
    root = Path(root).resolve()
    work = plan_import(image_path, root, clean_enclosed_hair_gaps=clean_enclosed_hair_gaps, resolver=resolver, **request)
    directory = resolve_path(output, resolver, strict=False)
    source, brief = work['source'], work['brief']
    copy = directory / '010_source' / f'external{work["suffix"]}'
    # The run keeps its own copy and refers to that one, so it stays valid when the original moves.
    brief['source']['paths'] = [str(copy)]
    manifest = {'schema_version': 1, 'project_id': brief['project_id'], 'asset_id': brief['asset_id'],
                'input_type': 'EXTERNAL_IMAGE', 'asset_brief': brief, 'output_class': 'NONPIXEL_IMAGE',
                'workflow': {'id': EXTERNAL, 'engine': 'none'}, 'generation': {'mode': 'IMPORT'},
                'imported_from': {'original': source['path'], **{key: source[key] for key in ('sha256', 'format', 'size')},
                                  'origin': 'NOT_RECORDED', ENCLOSED_GAP_OPTION: clean_enclosed_hair_gaps}}
    return _convert(directory, manifest, brief, work['delivery'], [(source, copy)], step='import_source_copy',
                    changed='IMPORT_SOURCE_CHANGED', external_engine=True)


def _convert(directory, manifest, brief, delivery, copies, *, step, changed, external_engine):
    """Copy the sources into a new run folder, deliver them and record the outcome either way."""
    directory.mkdir(parents=True, exist_ok=False)
    record = ExecutionRecord.start(directory)
    path = directory / 'run_manifest.json'
    manifest.update({'pipeline_steps': [], 'qa_results': [], 'outputs': [], 'timestamps': {'started': now()},
                     'status': 'RUNNING', 'game_ready': False})
    error = None
    try:
        write(path, manifest)
        (directory / '010_source').mkdir()
        for row, copy in copies:
            shutil.copyfile(row['path'], copy)
            if _sha256(copy) != row['sha256']:
                raise ValueError(f'{changed}: source changed while it was copied')
        manifest['pipeline_steps'].append({'step': step, 'status': 'PASS'})
        deliver([copy for _, copy in copies], brief, delivery, directory, manifest, external_engine=external_engine)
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
