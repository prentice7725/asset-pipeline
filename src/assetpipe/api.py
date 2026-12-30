"""High-level core contracts shared by CLI integrations; no MCP dependency."""
import copy
from .paths import resolve_path, validate_run_manifest
from pathlib import Path
import json
import shutil
from .brief import OUTPUT_CLASSES, make, validate
from .registry import load_registry
from .router import route
from ._ported.config import load_config
from ._ported.comfy_bridge.client import ComfyClient
from ._ported.aseprite_bridge.runner import find_aseprite, get_version

def factory_plan(request_path, root, *, allowed_roots=None):
    """Read-only M3.0 presentation; no change to six MCP argument schemas."""
    from .factory import plan_file
    return plan_file(request_path, root, allowed_roots=allowed_roots)

def factory_execute(request_path, root, *, authorize_generation=False, seed=None, allowed_roots=None):
    from .factory.executor import execute_file
    return execute_file(request_path, root, authorize_generation=authorize_generation,
                        seed=seed, allowed_roots=allowed_roots)

def capabilities(root, run_roots=()):
    registry = load_registry(root)
    config = load_config(Path(root) / 'config/pipeline.yaml')
    comfy_url = config.section('comfyui').get('base_url', 'http://127.0.0.1:8188')
    comfy = {'ready': False}
    stats = comfy_error = None
    try:
        stats = ComfyClient(comfy_url, request_timeout=2).check_connection()
        comfy = {'ready': True, 'version': stats.get('system', {}).get('comfyui_version')}
    except Exception as exc:
        comfy_error = exc
        comfy['reason'] = str(exc)
    aseprite = {'ready': False}
    try:
        executable = find_aseprite(config.section('aseprite').get('executable'))
        if executable:
            aseprite = {'ready': True, 'version': get_version(executable, timeout=5)}
    except Exception as exc:
        aseprite['reason'] = str(exc)
    from .model3d.blender import find_blender
    try:
        blender = {'ready': True, 'path': str(find_blender(config))}
    except Exception as exc:
        blender = {'ready': False, 'reason': str(exc)}
    from .pipelines.model_3d.rig import readiness as rig_readiness
    from .providers import EXTERNAL_ENGINES, diagnose_providers
    from .providers.comfyui import connection_diagnosis
    # A second /system_stats probe could time out while the first one answered (busy ComfyUI),
    # so provider_readiness.comfyui reuses the environment probe above.
    readiness = {'comfyui': connection_diagnosis(comfy_url, stats, comfy_error).as_dict(),
                 **diagnose_providers(config, EXTERNAL_ENGINES)}
    external = {k: {'engine': v['engine'], 'status': v['status'], 'selection': v.get('selection'), 'capabilities': v['capabilities'], 'validation': v.get('validation', {}).get('status'),
            **({'billing': v['billing'], 'pricing': v.get('pricing')} if v.get('billing') else {})}
        for k, v in registry.items() if v.get('engine', 'comfyui') != 'comfyui'}
    from .results.capabilities import completed_runs, matrix
    environment = {'comfyui': comfy, 'aseprite': aseprite, 'ffmpeg': {'ready': bool(shutil.which('ffmpeg'))}, 'blender': blender}
    # capabilities_v1: 인터페이스별 실제 지원 범위. 실행 권한을 주지 않으며 기존 필드는 그대로 둔다.
    runs = completed_runs(run_roots) if run_roots else None
    return {'capabilities_v1': matrix(registry, environment=environment, providers=readiness, runs=runs),
        'supported_output_classes': OUTPUT_CLASSES, 'input_types': ['DIRECT_PROMPT', 'REFERENCE_IMAGE', 'PROJECT_SOURCES'],
        'active_workflows': {k: {'output_class': v['output_class'], 'capabilities': v['capabilities'], 'tags': v['tags']} for k, v in registry.items() if v['status'] == 'ACTIVE'},
        # VALIDATED: 실제 생성 증거가 지금 그래프와 맞는 워크플로. workflow id로 지정하면 allow_experimental 없이 쓴다.
        'validated_workflows': {k: {'output_class': v['output_class'], 'capabilities': v['capabilities'], 'tags': v['tags'],
            'selection': v.get('selection'), 'presets': sorted(v.get('presets', {})), 'evidence_check': v.get('evidence_check')}
            for k, v in registry.items() if v['status'] == 'VALIDATED'},
        'providers': ['comfyui', 'aseprite', 'codex_cli', 'grok_cli', 'gemini_api'], 'provider_readiness': readiness, 'external_cli_workflows': external,
        'optional_recovery': {'pixel_art_fixer': 'OPTIONAL_RECOVERY_NOT_AUTO_DISPATCHED'},
        'environment_readiness': environment,
        'model_3d_rig': {'status': 'EXPERIMENTAL', 'tool': 'asset_reprocess', 'argument': 'rig_model', **rig_readiness(config)},
        'limitations': ['NONPIXEL_ANIMATION (nonpixel_motion_h3) is EXPERIMENTAL; request it by workflow id with allow_experimental. One run makes one action (idle, walk, run, attack, hit, downed) from one full-body character image on a transparent or plain background: 192 px cells by default, a sprite sheet with Godot and Phaser files. It generates a local video, so ComfyUI must be running; frames are picked automatically, and motion.source_video with motion.frames cuts the same video again without generating', 'MODEL_3D (model_3d_pixal3d) is EXPERIMENTAL; request it by workflow id with allow_experimental. It needs a front image (left, back and right are optional), Blender, and most of the free RAM and VRAM; no animation. asset_reprocess rig_model (EXPERIMENTAL) adds a skeleton to a finished humanoid model', 'gemini_api (nano_banana_3, nano_banana_3_edit) is EXPERIMENTAL and charged per call: get the user\'s OK before spending, then request it by workflow id with allow_experimental. Prompts and reference images are sent to Google; the output size tier follows constraints.resolution and the estimated price is recorded in the run', 'codex_cli/grok_cli are EXPERIMENTAL, NONPIXEL_IMAGE only; request them by workflow id with allow_experimental. Seed and native negative prompts are unsupported; exact size and transparency come from local delivery after generation; no automatic fallback between providers', 'krea2_pixel64 (VALIDATED, PIXEL_STATIC 64x64) needs the repository DoRA node installed in ComfyUI and is requested by workflow id; the opaque master and its transparent copy are candidates', 'Every finished output is a candidate whatever its checks say (they are reported in technical_qa); a person adopts or rejects files with `assetpipe adopt|reject FILE --reason ...`, and result_v1.review shows the decision', 'krea2_style_reference is EXPERIMENTAL; request it by workflow id with allow_experimental. One or two reference images set the style only; the prompt describes the subject, and identity is not kept', 'moss_image_edit: expression-only edits often change the face and the clothing, hair or skin color (13 recorded runs, 2026-12-16); compare every result with its source', 'BGM (audio_yue2_bgm) is EXPERIMENTAL; request it by workflow id with allow_experimental. Instrumental by default', 'SFX synth (sfx_rfxgen) is EXPERIMENTAL; it renders an explicit hash-pinned rfxgen .rfx (brief synth object, workflow id, allow_experimental) and never interprets prompts']}

def build_brief(*, request_text, output_class, asset_id='asset', source_documents=(), reference_image=None, prepared_brief=None, workflow_id=None, motion=None):
    if prepared_brief is not None:
        brief = copy.deepcopy(prepared_brief)
        if motion:
            brief['motion'] = {**brief.get('motion', {}), **motion}
        validate(brief)
        if brief['output_class'] != output_class:
            raise ValueError('Prepared brief output class differs from requested output')
    else:
        brief = make(asset_id=asset_id, output_class=output_class, prompt=request_text, reference=reference_image, motion=motion)
        if source_documents:
            brief['source'] = {'type': 'DOCUMENTS', 'paths': list(source_documents), 'references': [reference_image] if reference_image else []}
            brief['source_notes'] = [{'classification': 'UNSPECIFIED', 'text': 'Canonical facts require source extraction into a prepared brief', 'source': p} for p in source_documents]
            brief['unspecified_elements'].append('source-backed canonical traits')
    if source_documents:
        if brief['source']['type'] != 'DOCUMENTS' or set(brief['source']['paths']) != set(source_documents):
            raise ValueError('Document brief must identify exactly the supplied source documents')
        if any(note['source'] not in source_documents for note in brief['source_notes']):
            raise ValueError('Document notes must cite the supplied sources')
    if workflow_id:
        brief['workflow_preferences']['id'] = workflow_id
    return validate(brief)

SKELETON_ADVICE = ('Only if the character will be animated: use front, left and back views of the character in an A-pose, hands away '
                   'from the clothes, without bags or weapons touching the body (make props as separate models). A fused prop stretches with '
                   'the arm and no seed fixes it. After this run finishes, asset_reprocess rig_model adds the skeleton.')


def route_brief(brief, root, resolver=None):
    missing = []
    try:
        validate(brief)
        registry = load_registry(root)
        decision = route(brief, registry)
    except ValueError as exc:
        return {'status': 'BLOCKED', 'selected_pipeline': brief.get('output_class', 'UNKNOWN'), 'selected_workflow': None, 'reason': str(exc), 'required_capabilities': [], 'missing_requirements': [str(exc)], 'fallback_candidates': [], **getattr(exc, 'details', {})}
    if brief['source']['type'] == 'DOCUMENTS' and not brief['identity']['canonical_traits']:
        missing.append('Source-backed canonical traits must be extracted into a prepared brief before generation')
    selected = registry.get(decision.get('selected_workflow'))
    if selected is not None and brief['source']['type'] == 'REFERENCE_IMAGE':
        # The same check asset_generate runs, so a route never promises what generation will refuse.
        from .pipelines.nonpixel_image import reference_inputs
        try:
            reference_inputs(brief, selected)
        except ValueError as exc:
            missing.append(str(exc))
        decision = {**decision, 'max_reference_images': selected['max_reference_images']}
    if selected is not None and brief['output_class'] == 'NONPIXEL_ANIMATION' and not missing:
        from .nonpixel_motion import check_inputs
        try:
            _, reference = check_inputs(brief)
            # Seen before generating: enclosed background stays opaque unless motion.holes names it.
            decision = {**decision, 'motion_reference': {k: reference[k] for k in ('background', 'key', 'enclosed_background')}}
            if reference['enclosed_background']:
                decision['motion_reference']['advice'] = ('Look at each listed region: if it is background and not a highlight, pass its '
                    'seed_xy in motion.holes or use a transparent image. Left in, the video turns it into clothing or a white patch.')
        except ValueError as exc:
            missing.append(str(exc))
    if selected is not None and brief['output_class'] == 'MODEL_3D':
        # A skeleton is added after the model, but these views decide whether it can work.
        decision = {**decision, 'skeleton_advice': SKELETON_ADVICE}
    if selected is not None and brief['output_class'] == 'NONPIXEL_IMAGE':
        # Advice for the brief's author before anything is generated; it never blocks.
        from .prompts import from_brief
        from .prompts.style_notes import style_notes
        spec = from_brief(brief)
        notes = style_notes(brief, selected, spec, style_covered='style_selection' in decision,
                            instructed_exclusions=spec['negative'] if 'exclusion_handling' in decision else ())
        if notes:
            decision = {**decision, 'style_notes': notes}
    return {**decision, 'status': 'BLOCKED' if missing else 'ROUTED', 'selected_pipeline': brief['output_class'],
        'reason': decision['selection_reason'], 'missing_requirements': missing}

def route_project_brief(brief, root, resolver=None, *, style_book=None):
    """Apply the project's registered style references, then route. Returns ``(brief to run, decision)``."""
    from .style_references import bind
    try:
        brief, note = bind(validate(brief), root, style_book)
    except ValueError as exc:
        return brief, {'status': 'BLOCKED', 'selected_pipeline': brief.get('output_class', 'UNKNOWN'), 'selected_workflow': None,
                       'reason': str(exc), 'required_capabilities': [], 'missing_requirements': [str(exc)], 'fallback_candidates': []}
    decision = route_brief(brief, root, resolver)
    return brief, {**decision, 'project_style_reference': note} if note else decision

def inspect_manifest(path, resolver=None):
    path = resolve_path(path, resolver)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    # Same exemption as Factory: a CLI provider's original save location is provenance, not a read.
    validate_run_manifest(manifest, resolver)
    raw_status = manifest['status']
    if raw_status == 'FAILED':
        status = 'FAILED'
    elif 'REVIEW_REQUIRED' in raw_status:
        status = 'REVIEW_REQUIRED'
    else:
        status = raw_status
    route_path = resolve_path(path.parent / 'route_decision.json', resolver, strict=False)
    review = [raw_status] if status == 'REVIEW_REQUIRED' else []
    qa = [{'status': r.get('status'), 'step': r.get('step', 'pixel_gate' if 'alpha' in r else 'aseprite' if 'pixel_integrity' in r else 'qa'),
           **{key: r[key] for key in ('reasons', 'warnings') if r.get(key)}} for r in manifest.get('qa_results', [])]
    result = {'status': status, 'engine_status': raw_status, 'asset_id': manifest['asset_id'], 'output_class': manifest['output_class'],
        'workflow_id': manifest.get('workflow', {}).get('id'), 'workflow': manifest.get('workflow', {}),
        'manifest': str(path), 'qa': qa, 'outputs': manifest.get('outputs', []), 'review_items': review,
        'route': json.loads(route_path.read_text(encoding='utf-8')) if route_path.exists() else None,
        'error': manifest.get('error'), 'error_code': manifest.get('error_code'), 'provider': provider_summary(manifest), 'game_ready': manifest.get('game_ready', False)}
    previews = [r['preview']['path'] for r in manifest.get('portrait_delivery') or [] if r.get('preview')]
    if previews:
        result['delivery_previews'] = [str(resolve_path(p, resolver, strict=False)) for p in previews]
    delivery = transparent_summary(manifest, resolver)
    if delivery is not None:
        result['transparent_delivery'] = delivery
    approval = static_approval_summary(path, resolver) if manifest['output_class'] == 'PIXEL_STATIC' else None
    if approval is not None:
        if 'edited_static_approvals' in approval:
            result['edited_static_approvals'] = approval.pop('edited_static_approvals')
        if approval:
            result['static_approval'] = approval
    if manifest['output_class'] == 'PIXEL_STATIC' and status == 'REVIEW_REQUIRED' and not (approval or {}).get('valid'):
        # 사람 단계는 MCP로 대신하지 않는다. 다음에 무엇을 해야 하는지만 알려 준다.
        result['next_human_steps'] = {
            'RESOLUTION_REVIEW_REQUIRED': ['assetpipe review-resolution --run <run> --resolution <px> --reviewed-by <name> --reason <text>',
                                           'assetpipe export-static --run <run> --resolution-review <run>/resolution_review.json'],
            'EXPORT_READY_REVIEW_REQUIRED': ['open 060_aseprite/master.aseprite in Aseprite',
                                             'assetpipe approve-static --run <run> --reviewed-by <name> --reason <text> --aseprite-reviewed [--transparent <transparent.png>]'],
        }.get(raw_status, [])
    if manifest.get('model_receipt_path'):
        result['model_receipt'] = str(resolve_path(manifest['model_receipt_path'], resolver, strict=False))
    if manifest.get('operation') == 'RIG' and status == 'REVIEW_REQUIRED':
        result['review_advice'] = ('Look at review_sheet.png: arms and legs must bend as arms and legs, and nothing may tear. The GLB has no '
            'animation. Mixamo clips fit the bone names but start from a T-pose: retarget them, copying rotations lifts the arms.')
    if manifest.get('audio_clip_receipt_path'):
        receipt = resolve_path(manifest['audio_clip_receipt_path'],resolver,strict=False)
        if not receipt.is_relative_to(path.parent):
            raise ValueError('SFX receipt must remain inside its run')
        result['audio_clip_receipt'] = str(receipt)
    return result


def static_approval_summary(manifest_path, resolver=None):
    """기존 승인과 세션별 승인을 서로 독립적으로 다시 검증한다."""
    from .pipelines.pixel_static.approval import validate_approval, validate_edited_approval
    run = resolve_path(Path(manifest_path).parent, resolver)
    base = resolve_path(run / 'approval_record.json', resolver, strict=False)
    summary = _approval_item(base, validate_approval, resolver) if base.is_file() else {}
    root = resolve_path(run / '080_agent_edit', resolver, strict=False)
    if root == run / '080_agent_edit' and root.is_dir():
        items = [_approval_item(p, validate_edited_approval, resolver, run)
                 for p in sorted(root.glob('*/approval_record.json'))]
        if items:
            summary['edited_static_approvals'] = items
    return summary or None


def _approval_item(record_path, validate, resolver, run=None):
    try:
        path = resolve_path(record_path, resolver)
        record = json.loads(path.read_text(encoding='utf-8'))
        if run and (path != record_path or resolve_path(record['source_manifest'], resolver) != run / 'run_manifest.json'):
            raise ValueError('다른 run의 수정 승인입니다')
        validate(record.get('approved_export', ''), path, resolver)
    except (ValueError, OSError, KeyError, AttributeError, TypeError, StopIteration) as exc:
        return {'valid': False, 'record': str(record_path), 'error': str(exc)}
    delivery = record.get('delivery') or {}
    return {'valid': True, 'status': record['status'], 'record': str(record_path), 'approved_export': record['approved_export'],
            'reviewed_by': record['reviewed_by'], 'approved_at': record['approved_at'],
            'transparent': delivery.get('transparent'), 'transparent_possible_holes': delivery.get('possible_holes')}


def transparent_summary(manifest, resolver=None):
    """투명 납품본 상태와 구멍 가능성 수. 보고서는 같은 run 폴더 안의 것만 읽는다."""
    record = manifest.get('transparent_delivery')
    if not record:
        return None
    summary = {key: record[key] for key in ('status', 'reason', 'output', 'preview', 'aseprite_roundtrip', 'review') if key in record}
    if record.get('output'):
        report_path = resolve_path(Path(record['output']).parent / 'transparent_report.json', resolver, strict=False)
        if report_path.is_file():
            report = json.loads(report_path.read_text(encoding='utf-8'))
            regions = report.get('unresolved_enclosed_regions') or []
            summary['unresolved_enclosed_regions'] = len(regions)
            summary['possible_holes'] = report.get('possible_holes', len(regions))
    return summary


def provider_summary(manifest):
    """외부 CLI provider 실행 기록 중 검토에 필요한 요약만 돌려준다(로그·프롬프트 원문은 제외)."""
    record = manifest.get('generation', {}).get('provider')
    if not record:
        return None
    keys = ('provider_id', 'engine', 'tool', 'status', 'error_code', 'cli_version', 'model', 'auth', 'duration_seconds', 'request', 'usage_support', 'cost_estimate', 'reproducibility', 'negative_prompt_mode', 'retry')
    return {key: record[key] for key in keys if key in record}
