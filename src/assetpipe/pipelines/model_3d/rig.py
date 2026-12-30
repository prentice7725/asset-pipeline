"""One finished GLB to the same GLB with a skeleton (SkinTokens in ComfyUI). One attempt; a person decides."""
import re
from pathlib import Path

from ..._ported.comfy_bridge.client import ComfyClient
from ..._ported.comfy_bridge.runner import run_workflow
from ..._ported.comfy_bridge.workflow_loader import load_workflow
from ..._ported.errors import ExternalServiceError
from ...factory.provenance import fingerprint as sha
from ...manifests import now, write
from ...manifests.execution import ExecutionRecord
from ...model3d import MAX_SEED, blender, glb, preview, rig_qa
from ...providers.base import ProviderUnavailable

WORKFLOW = 'model_3d_rig_skintokens'
NODES = ('SkinTokensModelLoader', 'SkinTokensGenerator', 'Load3DAdvanced')
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')


def check_tools(config, workflow, timeout=None):
    """Raise ProviderUnavailable, saying what to do, unless Blender, ComfyUI, the nodes and the checkpoint are all there."""
    try:
        blender.find_blender(config)
    except Exception as exc:
        raise ProviderUnavailable('BLENDER_MISSING', f'BLENDER_MISSING: {exc}') from exc
    section = config.section('comfyui')
    url = str(section.get('base_url', 'http://127.0.0.1:8188'))
    client = ComfyClient(url, request_timeout=float(timeout or section.get('request_timeout_seconds', 30)))
    try:
        client.check_connection()
    except ExternalServiceError as exc:
        raise ProviderUnavailable('COMFYUI_NOT_RUNNING', f'COMFYUI_NOT_RUNNING: ComfyUI does not answer at {url}. Start ComfyUI, wait until '
                                  f'it is ready, then make the same request again; no run was started. ({exc})') from exc
    missing = [name for name in NODES if name not in (client._json(f'/object_info/{name}') or {})]
    if missing:
        raise ProviderUnavailable('COMFYUI_CUSTOM_NODE_MISSING', f'COMFYUI_CUSTOM_NODE_MISSING: {", ".join(missing)}; '
                                  'see docs/MODEL_3D.md for what to install, then restart ComfyUI')
    checkpoint = workflow.models['checkpoints']
    if checkpoint not in client.list_models('checkpoints'):
        raise ProviderUnavailable('COMFYUI_MODEL_MISSING', f'COMFYUI_MODEL_MISSING: checkpoints/{checkpoint}; '
                                  'see docs/MODEL_3D.md for what to install')


def readiness(config):
    """Whether a skeleton can be added right now, and what is missing if not. Never raises."""
    try:
        check_tools(config, load_workflow(WORKFLOW, Path(config.root) / 'config/workflows'), timeout=2)
    except Exception as exc:
        return {'ready': False, 'code': getattr(exc, 'code', type(exc).__name__), 'reason': str(exc)}
    return {'ready': True}


def preflight(source, config, workflow, seed, asset_id, project_id):
    """Everything that can fail before a run folder exists. Returns what was measured on the source."""
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError(f'MODEL_3D_RIG: the seed must be a whole number from 0 to {MAX_SEED}')
    for name in (asset_id, project_id):
        if not _NAME.fullmatch(name):
            raise ValueError(f'MODEL_3D_RIG: {name!r} is not a usable id (letters, digits, _ and -)')
    if source.suffix.lower() != '.glb':
        raise ValueError('MODEL_3D_RIG: the model must be a .glb file')
    document, _ = glb._chunks(source)
    if document.get('skins'):
        raise ValueError('MODEL_3D_RIG: the model already has a skeleton')
    if document.get('animations'):
        raise ValueError('MODEL_3D_RIG: the model already has animations')
    measured = glb.measure(source)
    check_tools(config, workflow)
    return measured


def rig(source, output, config, *, seed, asset_id=None, project_id='default'):
    """Write a new run at ``output``; the source model is only read. Returns the run manifest path."""
    source, directory = Path(source).resolve(strict=True), Path(output).resolve()
    asset_id = asset_id or source.stem
    workflow = load_workflow(WORKFLOW, Path(config.root) / 'config/workflows')
    measured = preflight(source, config, workflow, seed, asset_id, project_id)
    given = {'role': 'source', 'path': str(source), 'sha256': sha(source)}
    about = {'id': WORKFLOW, 'hash': workflow.sha256, 'version': workflow.version, 'model': workflow.models, 'status': 'EXPERIMENTAL'}
    directory.mkdir(parents=True, exist_ok=False)
    record = ExecutionRecord.start(directory)
    folder, work = directory / '020_model', directory / '030_review'
    folder.mkdir()
    work.mkdir()
    path, receipt_path = directory / 'run_manifest.json', folder / 'model_receipt.json'
    manifest = {'schema_version': 1, 'project_id': project_id, 'asset_id': asset_id, 'output_class': 'MODEL_3D', 'operation': 'RIG',
                'workflow': about, 'generation': {'mode': 'RIG', 'seed': seed, 'reference_inputs': [given], 'prompt_sent': False},
                'model_receipt_path': str(receipt_path), 'pipeline_steps': [], 'qa_results': [], 'outputs': [],
                'timestamps': {'started': now()}, 'status': 'RUNNING', 'game_ready': False}
    receipt = {'schema_version': 1, 'type': 'MODEL_3D_RIG_RECEIPT', 'project_id': project_id, 'asset_id': asset_id, 'run_id': directory.name,
               'seed': seed, 'inputs': [given], 'workflow': about, 'status': 'GENERATION_PENDING', 'artifacts': [], 'attempts': 1,
               'fallback': 'NONE', 'game_ready': False}

    def keep(role, item):
        receipt['artifacts'].append({'role': role, 'path': str(item), 'sha256': sha(item)})
        write(receipt_path, receipt)

    error = None
    try:
        write(path, manifest)
        write(receipt_path, receipt)
        record.mark('DISPATCH_IMMINENT', engine='comfyui', scope='PIPELINE')
        paths = run_workflow(config, workflow_name=WORKFLOW, prompt='', seed=seed, input_image=source,
                             output_dir=directory / '010_generation', filename_prefix=f'assetpipe/{project_id}/{asset_id}/{directory.name}')
        if len(paths) != 1 or paths[0].suffix.lower() != '.glb':
            raise ValueError(f'MODEL_3D_RIG expects one GLB from ComfyUI, got {[item.name for item in paths]}')
        if sha(source) != given['sha256']:
            raise ValueError('MODEL_3D_RIG_SOURCE_CHANGED: the model changed while it was being rigged')
        model = folder / f'{asset_id}_rigged.glb'
        model.write_bytes(paths[0].read_bytes())
        keep('MODEL_GLB', model)
        manifest['outputs'] = [str(model)]
        receipt['posing'], renders = blender.render_poses(config, model, work)
        report = {**rig_qa.analyze(source, model, receipt['posing']['poses']), 'path': str(model), 'sha256': sha(model)}
        report_path = folder / 'model_qa.json'
        write(report_path, report)
        keep('MODEL_QA', report_path)
        stretch = report['checks']['stretched_percent']
        note = (f"{measured['triangles']} triangles, {len(report['bones'])} bones, seed {seed}, "
                f"edges stretched over twice their length: at most {stretch['value']}% ({stretch['pose']}), checks {report['status']}")
        sheet = preview.build_sheet([(view, renders[view]) for view in blender.POSE_VIEWS], folder / 'review_sheet.png', columns=blender.POSES,
                                    notes=[note, *report['reasons'], *(f'WARNING {line}' for line in report['warnings'])])
        keep('REVIEW_SHEET', sheet)
        manifest['outputs'].append(str(sheet))
        manifest['qa_results'].append(report)
        manifest['pipeline_steps'].append({'step': report['step'], 'status': report['status']})
        record.mark('OUTPUTS_SECURED', outputs=len(manifest['outputs']), rejected=0)
        if report['status'] != 'PASS':
            raise ValueError('MODEL_3D_RIG_QA_FAILED: ' + '; '.join(report['reasons']))
        receipt['status'] = manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'
        write(receipt_path, receipt)
        record.mark('FINAL_QA', status=manifest['status'])
    except Exception as exc:
        error = exc
        receipt.update(status='FAILED', error=str(exc))
        write(receipt_path, receipt)
        manifest.update(status='FAILED', error=str(exc))
        record.error('EXECUTION_FAILED', type(exc).__name__)
    manifest['timestamps']['finished'] = now()
    write(path, manifest)
    record.finish(manifest['status'], manifest_written=True)
    if error is not None:
        raise error
    return path
