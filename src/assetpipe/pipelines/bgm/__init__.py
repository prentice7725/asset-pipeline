"""Text-to-BGM candidate generation; one attempt, listening review is always required.

YuE2 (audio_yue2_bgm) runs as its template does, planning a score before rendering, but in two
ComfyUI prompts: the plan comes back as text so an instrumental can move the planner's Vocal melody
into the Ins voice (the YuE2 authors' instrumental workflow) before audio is rendered. ACE Music V1
Flash (audio_ace_music_flash_bgm) plans and renders in one graph; empty lyrics make it instrumental.
"""
import hashlib
import json
import secrets
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from ..._ported.comfy_bridge.runner import run_workflow
from ...manifests import write

MUSIC_MODELS = {'audio_yue2_bgm': 'yue2', 'audio_ace_music_flash_bgm': 'ace_music_flash'}
YUE2_PLAN_WORKFLOW = 'audio_yue2_bgm_plan'


def preflight(brief):
    from ...prompts import from_brief
    from ...brief import validate
    from ...audio.bgm import music_contract
    validate(brief)
    if brief['output_class'] != 'BGM' or brief['source']['type'] not in {'PROMPT', 'DOCUMENTS'} or brief['source']['references']:
        raise ValueError('BGM supports text only')
    spec = from_brief(brief)
    if spec.get('textInImage') or spec.get('aspectRatio') or spec.get('negative') or brief.get('negative_prompt') or brief['forbidden_elements']:
        raise ValueError('Visual text, aspect ratio and negative prompts are not supported for BGM')
    return spec, music_contract(brief)


def music_model(workflow):
    model = MUSIC_MODELS.get(workflow.get('workflow_name'))
    if model is None:
        raise ValueError(f"BGM_WORKFLOW_UNSUPPORTED: no music text contract for {workflow.get('workflow_name')!r}")
    return model


def plan_score(config, *, style, lyrics, seed, directory):
    """Run YuE2GenerateABC once and return the score text. Writes the plan evidence first."""
    from ..._ported.comfy_bridge.client import ComfyClient, ExternalServiceError
    from ..._ported.comfy_bridge.runner import patch_workflow
    from ..._ported.comfy_bridge.workflow_loader import load_workflow
    section = config.section('comfyui')
    workflow = load_workflow(YUE2_PLAN_WORKFLOW, config.root / 'config' / 'workflows')
    client = ComfyClient(str(section.get('base_url', 'http://127.0.0.1:8188')),
                         request_timeout=float(section.get('request_timeout_seconds', 30)),
                         execution_timeout=float(section.get('execution_timeout_seconds', 1800)),
                         poll_interval=float(section.get('poll_interval_seconds', 1)))
    stats = client.check_connection()
    graph = patch_workflow(workflow, prompt=style, seed=seed, workflow_inputs={'lyrics': lyrics})
    write(directory / 'plan_workflow.json', graph)
    record = {'status': 'RUNNING', 'workflow': workflow.name, 'workflow_sha256': workflow.sha256,
              'workflow_version': workflow.version, 'models': workflow.models, 'prompt': style, 'lyrics': lyrics,
              'seed': seed, 'comfyui_version': stats.get('system', {}).get('comfyui_version'),
              'created_at_utc': datetime.now(timezone.utc).isoformat()}
    evidence = directory / 'plan_generation.json'
    try:
        record['prompt_id'] = prompt_id = client.queue_prompt(graph, f'assetpipe-{secrets.token_hex(8)}')
        write(evidence, record)
        deadline = time.monotonic() + client.execution_timeout
        while True:
            entry = client._json(f'/history/{prompt_id}').get(prompt_id)
            status = entry.get('status', {}) if isinstance(entry, dict) else {}
            if status.get('status_str') in {'error', 'failed'}:
                raise ExternalServiceError(f"ComfyUI score planning failed: {json.dumps(status.get('messages', []))[:2000]}")
            if status.get('completed') is True:
                texts = entry.get('outputs', {}).get(workflow.output_nodes[0], {}).get('text', [])
                if len(texts) != 1 or not isinstance(texts[0], str) or not texts[0].strip():
                    raise ExternalServiceError('ComfyUI score planning returned no score text')
                record.update(status='COMPLETED', completed_at_utc=datetime.now(timezone.utc).isoformat())
                write(evidence, record)
                return texts[0]
            if entry is None and not client._is_queued(prompt_id):
                # A finished prompt can leave the queue just before it shows in history; look once more.
                if prompt_id not in client._json(f'/history/{prompt_id}'):
                    raise ExternalServiceError(f'ComfyUI score planning prompt {prompt_id} was dropped by the server')
                continue
            if time.monotonic() > deadline:
                raise ExternalServiceError(f'ComfyUI score planning did not finish within {client.execution_timeout:g} seconds')
            time.sleep(client.poll_interval)
    except BaseException as exc:
        record.update(status='FAILED', error=f'{type(exc).__name__}: {exc}', failed_at_utc=datetime.now(timezone.utc).isoformat())
        write(evidence, record)
        raise


def _yue2_inputs(brief, spec, music, config, directory, seed, receipt):
    from ...audio.bgm import sha, style_text
    from ...audio.yue2_score import section_lyrics, vocal_to_instrumental, window_score
    style = style_text(brief, spec, music)
    lyrics = section_lyrics(music['duration_seconds'], loop=music['loop']) if music['instrumental'] else music['lyrics']
    score_dir = directory / '005_score'
    score_dir.mkdir()
    planned = plan_score(config, style=style, lyrics=lyrics, seed=seed, directory=score_dir)
    plan_path = score_dir / 'score_plan.abc'
    plan_path.write_text(planned, encoding='utf-8', newline='\n')
    receipt['artifacts'] += [{'role': 'SCORE_PLAN_ABC', 'path': str(plan_path), 'sha256': sha(plan_path)},
                             {'role': 'SCORE_PLAN_EVIDENCE', 'path': str(score_dir / 'plan_generation.json'),
                              'sha256': sha(score_dir / 'plan_generation.json')}]
    if music['instrumental']:
        rendered, transfer = vocal_to_instrumental(planned)
    else:
        rendered, transfer = planned, {'method': 'NONE', 'reason': 'vocal song: the planned Vocal melody is sung',
                                       'nominal_seconds': None}
    rendered, transfer['window'] = window_score(rendered, music['duration_seconds'], skip_intro=music['loop'])
    transfer['nominal_seconds'] = transfer['window']['window_seconds'] if transfer['window']['method'] != 'NONE' \
        else transfer['window']['planned_seconds']
    render_path, transfer_path = score_dir / 'score_render.abc', score_dir / 'score_transfer.json'
    render_path.write_text(rendered, encoding='utf-8', newline='\n')
    write(transfer_path, transfer)
    planned_seconds = transfer['window']['planned_seconds']
    if planned_seconds < music['duration_seconds'] - max(1.0, 0.1 * music['duration_seconds']):
        # The renderer follows the score; a shorter plan cannot reach the requested length.
        raise ValueError(f"BGM_SCORE_TOO_SHORT: the planned score lasts {planned_seconds:.1f} s for a "
                         f"{music['duration_seconds']} s request; audio was not rendered")
    receipt['artifacts'] += [{'role': 'SCORE_RENDER_ABC', 'path': str(render_path), 'sha256': sha(render_path)},
                             {'role': 'SCORE_TRANSFER', 'path': str(transfer_path), 'sha256': sha(transfer_path)}]
    receipt['score'] = {'planner': YUE2_PLAN_WORKFLOW, 'transfer': transfer['method'],
                        'window': {k: transfer['window'][k] for k in ('method', 'first_bar', 'end_bar', 'planned_bars')},
                        'nominal_seconds': transfer['nominal_seconds']}
    return style, {'duration_seconds': music['duration_seconds'], 'lyrics': lyrics, 'sampler_seed': seed, 'abc': rendered}


def _ace_inputs(brief, spec, music, seed):
    from ...audio.bgm import ace_caption
    caption = ace_caption(brief, spec, music)
    lyrics = '' if music['instrumental'] else music['lyrics']
    if len(caption) + len(lyrics) > 4096:
        raise ValueError('BGM_TEXT_TOO_LONG: ACE Music caption and lyrics are limited to 4,096 characters together')
    return caption, {'duration_seconds': music['duration_seconds'], 'lyrics': lyrics,
                     'music_seed': seed, 'sampler_seed': seed}


def run(brief, workflow, config, directory, manifest, seed):
    from ...paths import RootResolver
    from ...audio.bgm import sha, probe_flac, review_template, analyze_bgm, music_text_parts
    model = music_model(workflow)
    spec, music = preflight(brief)
    directory = Path(directory).resolve(strict=True)
    resolver = RootResolver([directory], base=directory)
    output = resolver(directory / '020_audio', strict=False)
    output.mkdir()  # One invocation only; do not dispatch again into a used run.
    receipt_path = output / 'bgm_receipt.json'
    receipt = {'schema_version': 1, 'type': 'BGM_RECEIPT', 'project_id': brief.get('project_id', 'default'),
               'asset_id': brief['asset_id'], 'run_id': directory.name, 'music': music, 'music_model': model,
               'status': 'GENERATION_PENDING', 'game_ready': False, 'listening_review': 'REQUIRED',
               'artifacts': [], 'attempts': 1, 'fallback': 'NONE', 'workflow': manifest.get('workflow', {})}
    manifest['audio_clip_receipt_path'] = str(receipt_path)
    manifest['game_ready'] = False
    write(receipt_path, receipt)
    try:
        if model == 'yue2':
            prompt, inputs = _yue2_inputs(brief, spec, music, config, directory, seed, receipt)
        else:
            prompt, inputs = _ace_inputs(brief, spec, music, seed)
        receipt['sent_text'] = {'prompt': prompt, 'lyrics': inputs['lyrics'],
                                'not_sent_brief_text': music_text_parts(spec)[1]}
        write(receipt_path, receipt)
        scope = hashlib.sha256(str(directory).encode()).hexdigest()[:12]
        paths = run_workflow(config, workflow_name=workflow['workflow_name'], prompt=prompt,
            seed=seed, output_dir=directory / '010_generation', workflow_inputs=inputs,
            filename_prefix=f'assetpipe/{receipt["project_id"]}/{brief["asset_id"]}/{scope}')
        paths = [resolver(p) for p in paths]
        manifest['outputs'] = [str(p) for p in paths]
        receipt['artifacts'] += [{'role': 'ORIGINAL_FLAC', 'path': str(p), 'sha256': sha(p)} for p in paths]
        write(receipt_path, receipt)
        if len(paths) != 1:
            raise ValueError('BGM expects one audio candidate')
        original = probe_flac(paths[0])
        next(a for a in receipt['artifacts'] if a['role'] == 'ORIGINAL_FLAC')['format'] = original
        generated = resolver(directory / '010_generation/generation.json')
        receipt['generation_evidence'] = {'path': str(generated), 'sha256': sha(generated)}
        wav = resolver(output / (brief['asset_id'] + '.wav'), strict=False)
        subprocess.run(['ffmpeg', '-nostdin', '-n', '-v', 'error', '-i', str(paths[0]), '-c:a', 'pcm_s16le', str(wav)],
            check=True, capture_output=True, timeout=120)
        manifest['outputs'].append(str(wav))
        receipt['artifacts'].append({'role': 'PCM_WAV', 'path': str(wav), 'sha256': sha(wav)})
        report = analyze_bgm(wav, music)
        report['sha256'] = sha(wav)
        if report['sample_rate'] != original['sample_rate'] or report['channels'] != original['channels']:
            report['status'] = 'FAIL'
            report['reasons'].append('Source sample rate/channels changed')
        qa_path = output / 'audio_qa.json'
        write(qa_path, report)
        receipt['qa'] = {'path': str(qa_path), 'sha256': sha(qa_path)}
        receipt['sample_format'] = {k: report[k] for k in ['sample_rate', 'channels', 'duration_seconds', 'requested_duration_seconds', 'peak', 'rms', 'clipped_sample_fraction']}
        receipt['loop_point'] = {k: v for k, v in report['loop'].items() if k.startswith('loop_') or k == 'method'} if music['loop'] else None
        manifest['qa_results'].append(report)
        manifest['pipeline_steps'].append({'step': 'bgm_audio_qa', 'status': report['status']})
        if report['status'] == 'FAIL':
            raise ValueError('BGM audio QA failed; listening/export approval blocked: ' + '; '.join(report['reasons']))
        receipt['status'] = 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED'
        write(receipt_path, receipt)
        write(output / 'listening_review_template.json', review_template(directory))
        manifest['status'] = receipt['status']
    except Exception as exc:
        receipt.update(status='FAILED', error=str(exc))
        manifest['status'] = 'FAILED'
        write(receipt_path, receipt)
        raise
