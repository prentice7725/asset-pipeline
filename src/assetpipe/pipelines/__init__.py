from pathlib import Path
import secrets
import json
from uuid import uuid4
from ..brief import validate
from ..registry import load_registry
from ..router import route
from ..manifests import write, now
from ..manifests.execution import ExecutionRecord
from .._ported.config import load_config
from ..providers.base import ProviderError
from ..providers.cli_runner import assert_not_nested
from . import pixel_animation, pixel_static, nonpixel_image, nonpixel_animation


def revalidate_static_candidate(brief, candidate, root, output):
    """Import a PNG without generation or approval, then run the unchanged static gates."""
    import hashlib
    import shutil
    from PIL import Image
    assert_not_nested()
    validate(brief)
    if brief['output_class'] != 'PIXEL_STATIC':
        raise ValueError('Existing-candidate revalidation requires PIXEL_STATIC')
    candidate = Path(candidate).resolve()
    with Image.open(candidate) as image:
        if image.format != 'PNG':
            raise ValueError('Existing static candidate must be a PNG')
        image.load()
    root, directory = Path(root).resolve(), Path(output).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / 'run_manifest.json'
    manifest = {'schema_version': 1, 'asset_id': brief['asset_id'], 'asset_brief': brief,
        'output_class': 'PIXEL_STATIC', 'input_type': 'EXISTING_CANDIDATE',
        'workflow': {'execution': 'NOT_EXECUTED_EXISTING_CANDIDATE'},
        'generation': {'mode': 'EXISTING_CANDIDATE_REVALIDATION', 'new_requests': 0,
            'source': str(candidate), 'source_sha256': hashlib.sha256(candidate.read_bytes()).hexdigest(),
            'source_generation_parameters': 'UNKNOWN_NOT_INFERRED'},
        'pipeline_steps': [], 'qa_results': [], 'outputs': [],
        'timestamps': {'started': now()}, 'status': 'RUNNING', 'game_ready': False}
    write(path, manifest)
    try:
        from ..api import route_brief
        decision = route_brief(brief, root)
        decision['execution_mode'] = 'EXISTING_CANDIDATE_REVALIDATION'
        write(directory / 'route_decision.json', decision)
        if decision['status'] == 'BLOCKED':
            raise ValueError(decision['reason'])
        saved = directory / '010_existing_candidate/source.png'
        saved.parent.mkdir()
        shutil.copyfile(candidate, saved)
        if hashlib.sha256(saved.read_bytes()).hexdigest() != manifest['generation']['source_sha256']:
            raise ValueError('Existing candidate changed during import')
        manifest['generation']['saved_source'] = str(saved)
        pixel_static.process_candidate(saved, brief, load_config(root / 'config/pipeline.yaml'), directory, manifest)
    except Exception as exc:
        manifest.update(status='FAILED', error=str(exc))
        raise
    finally:
        manifest['timestamps']['finished'] = now()
        write(path, manifest)
    return path

def create(brief, root, output=None, seed=None, *, resolver=None, clip=None, expected_workflow=None,
           motion_job=None, motion_plan_sha256=None, authorization=None, authorize_generation=False, palette_source=None):
    # 생성 CLI 안에서 다시 시작된 assetpipe 실행(재귀·무한 호출)은 어떤 작업도 하기 전에 거부한다.
    assert_not_nested()
    if motion_job is not None:
        if brief is not None or seed is not None or clip is not None or expected_workflow is not None:
            raise ValueError('Explicit motion job cannot be combined with brief, seed, clip or workflow overrides')
        return nonpixel_animation.run(job=motion_job, plan_sha256=motion_plan_sha256,
            output=output, root=root, authorization=authorization,
            authorize_generation=authorize_generation,
            allowed_roots=resolver.roots if resolver is not None else None)
    if motion_plan_sha256 is not None or authorization is not None or authorize_generation:
        raise ValueError('Motion authorization and plan require an explicit motion job')
    validate(brief)
    if resolver is not None:
        from ..paths import validate_references
        validate_references(brief, resolver)
    if clip is not None and brief['output_class'] != 'SFX':
        raise ValueError('Clip metadata is only supported for SFX')
    root = Path(root).resolve()
    project_id = brief.get('project_id', 'default')
    directory = Path(output).resolve() if output else root / 'workspace' / project_id / 'runs' / brief['asset_id'] / uuid4().hex[:12]
    if resolver is not None:
        directory = resolver(directory, strict=False)
    # 순수 입력 오류는 실행 폴더를 만들기 전에 거부한다.
    if palette_source is not None and brief['constraints']['palette'] != palette_source['colors']:
        raise ValueError('PALETTE_SOURCE_MISMATCH: brief palette differs from the pinned palette file')
    directory.mkdir(parents=True, exist_ok=False)
    # 시작 증거는 run 안의 별도 파일에 배타적으로 만든다. 같은 폴더에 두 번 진입할 수 없다.
    record = ExecutionRecord.start(directory)
    manifest = {'schema_version': 1, 'project_id': project_id, 'asset_id': brief['asset_id'], 'input_type': brief['source']['type'], 'asset_brief': brief,
        'output_class': brief['output_class'], 'workflow': {}, 'generation': {}, 'pipeline_steps': [], 'qa_results': [],
        'outputs': [], 'timestamps': {'started': now()}, 'status': 'RUNNING', 'game_ready': False}
    if palette_source is not None:
        manifest['palette_source'] = {k: palette_source[k] for k in ('path', 'sha256', 'format', 'color_count')}
    path = directory / 'run_manifest.json'
    error = None
    try:
        write(path, manifest)
        registry = load_registry(root)
        # Keep CLI/direct execution on the same blocking preflight used by MCP.
        # The import is local to avoid an import cycle while api.py imports pixel animation preflight.
        from ..api import route_brief
        decision = route_brief(brief, root, resolver)
        write(directory / 'route_decision.json', decision)
        if decision.get('style_selection'):
            manifest['style_selection'] = decision['style_selection']
        if decision.get('override'):
            manifest['override'] = decision['override']
        if decision['status'] == 'BLOCKED':
            raise ValueError('; '.join(decision['missing_requirements']) or decision['reason'])
        workflow = registry[decision['selected_workflow']]
        if expected_workflow is not None and expected_workflow != {'id': decision['selected_workflow'], 'hash': workflow['hash']}:
            raise ValueError('FACTORY_AUTHORIZATION_MISMATCH: dispatch workflow changed')
        engine = workflow.get('engine', 'comfyui')
        manifest['workflow'] = {'id': decision['selected_workflow'], 'hash': workflow['hash'], 'version': workflow['version'], 'model': workflow['models'], 'loras': workflow.get('loras', workflow['models'].get('loras', []))}
        if engine != 'comfyui':
            manifest['workflow'].update({'engine': engine, 'selection': workflow.get('selection'), 'status': workflow['status']})
        manifest['pipeline_steps'].append({'step': 'router', 'status': 'PASS', 'mode': decision['execution_mode']})
        chosen_seed = secrets.randbits(32) if seed is None else seed
        manifest['generation'] = {'seed': chosen_seed, 'resolution': brief['constraints']['resolution'], 'prompt': brief.get('prompt'), 'negative_prompt': brief.get('negative_prompt', ''), 'comfy_prompt_id': None, 'mode': decision['execution_mode']}
        if engine != 'comfyui':
            # CLI provider는 seed와 정확한 재현을 지원하지 않는다. 임의 seed를 만들어 기록하지 않고 미지원으로 표시한다.
            manifest['generation'].update({'seed': None, 'seed_support': 'UNSUPPORTED', 'requested_seed': seed, 'exact_reproduction': 'UNSUPPORTED', 'comfy_prompt_id': None})
        write(path, manifest)
        config = load_config(root / 'config/pipeline.yaml')
        kind = brief['output_class']
        # 여기부터 provider 코드가 실행된다. 이 표시는 큐 접수 증거가 아니다.
        record.mark('DISPATCH_IMMINENT', engine=engine, scope='PIPELINE')
        if kind == 'SFX':
            from .sfx import run
            if clip is None:
                run(brief, workflow, config, directory, manifest, chosen_seed)
            else:
                run(brief, workflow, config, directory, manifest, chosen_seed, clip=clip)
        elif kind == 'BGM':
            from .bgm import run
            run(brief, workflow, config, directory, manifest, chosen_seed)
        elif kind == 'PIXEL_ANIMATION':
            pixel_animation.run(brief, config, directory, manifest)
        elif kind == 'PIXEL_STATIC':
            pixel_static.run(brief, workflow, config, directory, manifest, chosen_seed)
        elif kind == 'NONPIXEL_IMAGE':
            if decision.get('override'):
                # Validate the existing model-specific compiler before reserving
                # a single dispatch. No recipe/capability bypass on this path.
                from ..prompts import compile_prompt
                from ..styles.overrides import reserve_generation
                manifest['generation']['compiled_prompt'] = compile_prompt(brief, workflow, root)
                manifest['override']['budget_reservation'] = reserve_generation(brief, root, decision)
                record.reference('budget_reservation', 'run_manifest.json#/override/budget_reservation')
                manifest['override']['generation_state'] = 'DISPATCH_STARTED'
                write(path, manifest)
            # CLI provider에는 임의로 만든 seed를 넘기지 않는다(사용자가 지정한 값만 '요청됨'으로 기록).
            nonpixel_image.run(brief, workflow, config, directory, manifest, chosen_seed if engine == 'comfyui' else seed)
            if decision.get('override'):
                manifest['override']['generation_state'] = 'GENERATED_REVIEW_REQUIRED'
        else:
            nonpixel_animation.run()
        record.mark('OUTPUTS_SECURED', outputs=len(manifest['outputs']),
                    rejected=len(manifest['generation'].get('rejected_outputs', [])))
        record.mark('FINAL_QA', status=manifest['status'])
    except BaseException as exc:
        error = exc
        if isinstance(exc, Exception):
            # 사용자 조치가 필요한 provider 상태(BLOCKED/UNAVAILABLE)는 일반 실패와 구분해 기록한다.
            manifest['status'] = exc.status if isinstance(exc, ProviderError) else 'FAILED'
            manifest['error'] = str(exc)
            if isinstance(exc, ProviderError):
                manifest['error_code'] = exc.code
        _note(record, exc.code if isinstance(exc, ProviderError) else 'EXECUTION_FAILED', type(exc).__name__)
    # 최종화: 손상된 보조 기록은 각자 처리한다. 최초 오류를 덮지 않고 부수 오류로 따로 남긴다.
    secondary = _merge_sidecars(directory, brief, manifest)
    manifest['timestamps']['finished'] = now()
    if error is None and secondary:
        manifest.update(status='FAILED', error='FINALIZATION_FAILED: ' + ', '.join(secondary),
                        error_code='FINALIZATION_FAILED')
        error = RuntimeError(manifest['error'])
    for code in secondary:
        _note(record, code)
    written = True
    try:
        write(path, manifest)
    except Exception as exc:
        # 마지막 쓰기가 실패하면 성공을 반환하지 않는다. 앞선 실패가 있으면 그것이 원인으로 남는다.
        written = False
        _note(record, 'MANIFEST_WRITE_FAILED', type(exc).__name__)
        error = error or exc
    try:
        record.finish(manifest['status'], manifest_written=written)
    except Exception as exc:
        error = error or exc
    if error is not None:
        raise error
    return path


def _note(record, code, kind=None):
    """Record an error on the execution record without replacing the error being handled."""
    try:
        record.error(code, kind)
    except Exception:
        pass


def _merge_sidecars(directory, brief, manifest):
    """Copy provider sidecars into the manifest; return a code for each one that is unreadable."""
    import hashlib
    secondary = []
    compiled_path = directory / '010_generation/compiled_prompt.json'
    if compiled_path.exists():
        try:
            manifest['generation']['compiled_prompt'] = json.loads(compiled_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            secondary.append('COMPILED_PROMPT_UNREADABLE')
    generation = directory / '010_generation/generation.json'
    if generation.exists():
        try:
            generated = json.loads(generation.read_text(encoding='utf-8'))
            merged = {'seed': generated['seed'], 'prompt': generated['prompt'], 'negative_prompt': generated['negative_prompt'], 'comfy_prompt_id': generated['prompt_id'], 'resolution': [generated['generation_parameters'].get('width'), generated['generation_parameters'].get('height')], 'parameters': generated['generation_parameters']}
            audio = brief['output_class'] in {'SFX', 'BGM'}
            if audio:
                merged.pop('resolution')
                merged['duration_seconds'] = generated['generation_parameters']['duration_seconds']
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            secondary.append('GENERATION_RECORD_UNREADABLE')
        else:
            manifest['generation'].update(merged)
            if audio:
                manifest['generation'].pop('resolution', None)
    if manifest.get('override'):
        try:
            originals = manifest['outputs'] + manifest['generation'].get('rejected_outputs', [])
            manifest['override']['original_outputs'] = [
                {'path': str(file), 'sha256': hashlib.sha256(Path(file).read_bytes()).hexdigest()}
                for file in dict.fromkeys(originals) if Path(file).is_file()]
        except OSError:
            secondary.append('ORIGINAL_OUTPUT_UNREADABLE')
    return secondary
