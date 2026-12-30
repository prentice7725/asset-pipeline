"""A finished BGM run to a new run that holds a loopable cut of the same track. No generation; the earlier run is only read."""
import json
import wave
from pathlib import Path

import numpy as np

from ...audio.bgm import analyze_bgm, music_contract, review_template, sha
from ...audio.loop import METHOD, SETTINGS, find_loop
from ...manifests import now, write
from ...manifests.execution import ExecutionRecord
from ...paths import resolve_path

WORKFLOW = 'bgm_loop_cut'
PREVIEW_SECONDS = 6


def plan(manifest_path, resolver=None):
    """The unchanged WAV of a finished BGM run. A track kept by a run that failed its checks can be used too."""
    manifest_path = resolve_path(manifest_path, resolver)
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('output_class') != 'BGM':
        raise ValueError('BGM_LOOP: the run is not a BGM run')
    if manifest.get('operation') == 'LOOP_CUT':
        raise ValueError('BGM_LOOP: this run is already a loop cut; use the run it was cut from')
    if manifest.get('status') not in ('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'FAILED'):
        raise ValueError('BGM_LOOP: the run is not finished')
    receipt_path = manifest_path.parent / '020_audio/bgm_receipt.json'
    receipt = json.loads(receipt_path.read_text(encoding='utf-8')) if receipt_path.is_file() else {}
    waves = [item for item in receipt.get('artifacts', []) if item['role'] == 'PCM_WAV']
    if len(waves) != 1:
        raise ValueError('BGM_LOOP: the run kept no finished track')
    source = resolve_path(waves[0]['path'], resolver)
    if not source.is_relative_to(manifest_path.parent) or sha(source) != waves[0]['sha256']:
        raise ValueError('BGM_LOOP_SOURCE_CHANGED: the track no longer matches its recorded SHA-256')
    return {'manifest': manifest, 'receipt': receipt, 'source': source, 'sha256': waves[0]['sha256']}


def _save(path, samples, rate):
    with wave.open(str(path), 'wb') as stream:
        stream.setnchannels(samples.shape[1])
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes((np.clip(samples, -1, 1) * 32767).round().astype('<i2').tobytes())
    return path


def cut(manifest_path, output, resolver=None):
    """Write a new run at ``output``. Returns its manifest path."""
    work, directory = plan(manifest_path, resolver), Path(output).resolve()
    parent, earlier, source = work['manifest'], work['receipt'], work['source']
    asset_id, project_id = parent['asset_id'], parent.get('project_id', 'default')
    given = {'role': 'source', 'path': str(source), 'sha256': work['sha256']}
    about = {'id': WORKFLOW, 'version': '1.0.0', 'method': METHOD, 'settings': SETTINGS}
    directory.mkdir(parents=True, exist_ok=False)
    record = ExecutionRecord.start(directory)
    folder = directory / '020_audio'
    folder.mkdir()
    path, receipt_path = directory / 'run_manifest.json', folder / 'bgm_receipt.json'
    manifest = {'schema_version': 1, 'project_id': project_id, 'asset_id': asset_id, 'output_class': 'BGM', 'operation': 'LOOP_CUT',
                'workflow': about, 'generation': {'mode': 'LOOP_CUT', 'reference_inputs': [given], 'prompt_sent': False},
                'audio_clip_receipt_path': str(receipt_path), 'pipeline_steps': [], 'qa_results': [], 'outputs': [],
                'timestamps': {'started': now()}, 'status': 'RUNNING', 'game_ready': False}
    # The source is named without its path: a receipt is checked against its own run folder only.
    receipt = {'schema_version': 1, 'type': 'BGM_RECEIPT', 'operation': 'LOOP_CUT', 'project_id': project_id, 'asset_id': asset_id,
               'run_id': directory.name, 'cut_from': {'run_id': source.parent.parent.name, 'file': source.name, 'sha256': work['sha256']},
               'music_model': earlier.get('music_model'), 'status': 'GENERATION_PENDING', 'game_ready': False,
               'listening_review': 'REQUIRED', 'artifacts': [], 'attempts': 1, 'fallback': 'NONE', 'workflow': about}
    error = None
    try:
        write(path, manifest)
        write(receipt_path, receipt)
        with wave.open(str(source), 'rb') as stream:
            rate, channels = stream.getframerate(), stream.getnchannels()
            samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype='<i2').reshape(-1, channels).astype(np.float32) / 32768
        loop, found = find_loop(samples, rate)
        if sha(source) != work['sha256']:
            raise ValueError('BGM_LOOP_SOURCE_CHANGED: the track changed while it was being cut')
        music = music_contract({'bgm': {**earlier['music'], 'loop': True, 'duration_seconds': round(len(loop) / rate, 3)}})
        receipt.update(music=music, cut=found)
        track = _save(folder / f'{asset_id}_loop.wav', loop, rate)
        edge = PREVIEW_SECONDS * rate
        preview = _save(folder / 'seam_preview.wav', np.concatenate([loop[-edge:], loop[:edge]]), rate)
        for role, item in (('PCM_WAV', track), ('SEAM_PREVIEW', preview)):
            receipt['artifacts'].append({'role': role, 'path': str(item), 'sha256': sha(item)})
            manifest['outputs'].append(str(item))
        report = analyze_bgm(track, music)
        if found['similarity'] < SETTINGS['advisory_similarity']:
            manifest['loop_note'] = 'The two joined parts are not very alike; listen to seam_preview.wav first'
        qa_path = folder / 'audio_qa.json'
        write(qa_path, {**report, 'sha256': sha(track)})
        receipt['qa'] = {'path': str(qa_path), 'sha256': sha(qa_path)}
        receipt['loop_point'] = {key: value for key, value in report['loop'].items() if key.startswith('loop_') or key == 'method'}
        manifest['qa_results'].append(report)
        manifest['pipeline_steps'].append({'step': report['step'], 'status': report['status']})
        manifest['loop_cut'] = found
        record.mark('OUTPUTS_SECURED', outputs=len(manifest['outputs']), rejected=0)
        if report['status'] == 'FAIL':
            raise ValueError('BGM audio QA failed: ' + '; '.join(report['reasons']))
        receipt['status'] = manifest['status'] = 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED'
        write(receipt_path, receipt)
        write(folder / 'listening_review_template.json', review_template(directory))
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
