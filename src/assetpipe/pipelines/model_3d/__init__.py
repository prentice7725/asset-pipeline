"""Directional images to one light GLB: generate, reduce, render, check. One attempt; a person decides."""
import shutil
from pathlib import Path

from ..._ported.comfy_bridge.client import ComfyClient
from ..._ported.comfy_bridge.runner import run_workflow
from ...factory.provenance import fingerprint as sha
from ...manifests import write
from ...model3d import MAX_SEED, blender, preview, projection, qa, settings, view_paths
from ..nonpixel_image import reference_inputs

SLOTS = {'left': 'view_left', 'back': 'view_back', 'right': 'view_right'}


def preflight(brief, workflow, config, seed):
    """Everything that can fail cheaply, before a three-minute generation. Returns (settings, views, rows)."""
    if seed > MAX_SEED:
        raise ValueError(f'MODEL_3D seeds must not exceed {MAX_SEED}')
    rows = reference_inputs(brief, workflow)
    views = view_paths(brief)
    names = {str(Path(path).resolve()): view for view, path in views.items()}
    if len(names) != len(views):
        raise ValueError('MODEL_3D: the same image file is given for more than one view')
    for row in rows:
        row['view'] = names[row['path']]
    blender.find_blender(config)
    return settings(brief), views, rows


def _client(config):
    section = config.section('comfyui')
    return ComfyClient(str(section.get('base_url', 'http://127.0.0.1:8188')),
                       request_timeout=float(section.get('request_timeout_seconds', 30)))


def run(brief, workflow, config, directory, manifest, seed):
    chosen, views, rows = preflight(brief, workflow, config, seed)
    manifest['generation'].update(reference_inputs=rows, prompt_sent=False)
    folder, work = directory / '020_model', directory / '030_review'
    folder.mkdir()
    work.mkdir()
    receipt_path = folder / 'model_receipt.json'
    receipt = {'schema_version': 1, 'type': 'MODEL_3D_RECEIPT', 'project_id': brief.get('project_id', 'default'),
               'asset_id': brief['asset_id'], 'run_id': directory.name, 'settings': chosen, 'inputs': rows,
               'workflow': manifest.get('workflow', {}), 'status': 'GENERATION_PENDING', 'artifacts': [],
               'attempts': 1, 'fallback': 'NONE', 'game_ready': False}
    manifest['model_receipt_path'] = str(receipt_path)

    def keep(role, path):
        receipt['artifacts'].append({'role': role, 'path': str(path), 'sha256': sha(path)})
        write(receipt_path, receipt)

    write(receipt_path, receipt)
    try:
        client = _client(config)
        # The shape and texture models need nearly all memory, so other models leave first, unless
        # someone else's job is running or waiting; ComfyUI then manages memory as it always does.
        receipt['memory_release'] = {'before_generation': client.release_models()}
        paths = run_workflow(config, workflow_name=workflow['workflow_name'], prompt='', seed=seed,
                             input_image=Path(views['front']), output_dir=directory / '010_generation',
                             reference_images={SLOTS[view]: Path(path) for view, path in views.items() if view != 'front'},
                             filename_prefix=f"assetpipe/{receipt['project_id']}/{brief['asset_id']}/{directory.name}")
        models = [path for path in paths if path.suffix.lower() == '.glb']
        pictures = [path for path in paths if path.suffix.lower() == '.png']
        if len(models) != 1 or len(pictures) != len(views):
            raise ValueError(f'MODEL_3D expects one GLB and {len(views)} view images from ComfyUI, got {len(models)} and {len(pictures)}')
        crops = dict(zip(views, pictures))  # the workflow saves them in rig order, as view_paths lists them
        keep('MODEL_SOURCE_GLB', models[0])
        for view, path in crops.items():
            keep(f'{view.upper()}_REFERENCE_CROP', path)
        # Blender runs next on the same machine; give back what the generation loaded.
        receipt['memory_release']['after_generation'] = client.release_models()
        model = folder / f"{brief['asset_id']}.glb"
        paint = chosen['view_projection']
        baked = folder / f"{brief['asset_id']}_baked.glb" if paint else model
        receipt['reduction'] = blender.reduce_model(
            config, models[0], baked, work, name=brief['asset_id'], target_triangles=chosen['target_triangles'],
            texture_size=chosen['texture_size'], texture_focus=chosen.get('texture_focus'))
        if paint:
            keep('MODEL_BAKED_GLB', baked)
            receipt['projection'] = projection.project(baked, crops, model)
            if receipt['projection']['status'] == 'SKIPPED':
                shutil.copyfile(baked, model)
        else:
            receipt['projection'] = {'status': 'OFF', 'views': {}}
        keep('MODEL_GLB', model)
        manifest['outputs'] = [str(model)]
        receipt['rendering'], renders = blender.render_views(config, {
            'source': models[0], **({'baked': baked} if paint else {}), 'reduced': model}, work)
        report = {**qa.analyze(model, chosen, source_renders=renders['source'], model_renders=renders['reduced'],
                               front_image=crops['front'], baked_renders=renders.get('baked')),
                  'projection': receipt['projection'], 'path': str(model), 'sha256': sha(model)}
        report['warnings'] += [
            f"view_projection: the {view} image was not painted on; its outline matches the model by {row['outline_match']:.0%} "
            f"(limit {projection.MIN_OUTLINE_MATCH:.0%})"
            for view, row in receipt['projection']['views'].items() if row['status'] == 'SKIPPED']
        report_path = folder / 'model_qa.json'
        write(report_path, report)
        keep('MODEL_QA', report_path)
        measured = report['measured']
        note = (f"{measured['triangles']} triangles, {len(measured['textures'])} texture(s) of {chosen['texture_size']} px, "
                f"{measured['bytes'] / 1024:.0f} KB, outline difference {report['silhouette']['mean_percent']}%, "
                f"open edges {measured['open_edges']}, painted {receipt['projection'].get('painted_percent', 0)}%, checks {report['status']}")
        sheet = preview.build_sheet(
            [(f"source ({receipt['reduction']['source_triangles']} triangles)", renders['source']),
             *([('before painting', renders['baked'])] if paint else []),
             (f"{'delivered' if paint else 'reduced'} ({measured['triangles']} triangles)", renders['reduced'])],
            folder / 'review_sheet.png', notes=[note, *report['reasons'], *(f'WARNING {line}' for line in report['warnings'])])
        keep('REVIEW_SHEET', sheet)
        manifest['outputs'].append(str(sheet))
        manifest['qa_results'].append(report)
        manifest['pipeline_steps'].append({'step': 'model_3d_qa', 'status': report['status']})
        if report['status'] != 'PASS':
            raise ValueError('MODEL_3D_QA_FAILED: ' + '; '.join(report['reasons']))
        receipt['status'] = manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'
        write(receipt_path, receipt)
    except Exception as exc:
        receipt.update(status='FAILED', error=str(exc))
        write(receipt_path, receipt)
        raise
