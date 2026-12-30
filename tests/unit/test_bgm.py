"""Offline BGM contract: synthetic calibration audio only; no model calls, queued prompts or real approvals."""
import json
import shutil
import subprocess
import wave
from pathlib import Path
import numpy as np
import pytest
import yaml
from assetpipe.brief import make, validate
from assetpipe.registry import load_registry
from assetpipe.router import route
from assetpipe.audio.bgm import (CHECKS, ace_caption, analyze_bgm, music_contract, music_text_parts, record_review,
                                 seam_check, style_text, validate_receipt)
from assetpipe.pipelines import bgm
from assetpipe.audio.yue2_score import parse

ROOT = Path(__file__).resolve().parents[2]
RATE = 24000
SCORE = ROOT / 'tests/fixtures/yue2_native_score_instrumental_prompt.abc'


def music_brief(**settings):
    brief = make(asset_id='forest', output_class='BGM', prompt='calm forest exploration theme, harp and flute')
    if settings:
        brief['bgm'] = {'duration_seconds': 10, **settings}
    return brief


def tone(seconds=10, cycles_per_second=440, fade=False, extra_quarter=False):
    n = int(RATE * seconds) + (RATE // cycles_per_second // 4 if extra_quarter else 0)
    samples = np.sin(2 * np.pi * cycles_per_second * np.arange(n) / RATE) * 8000
    if fade:
        samples *= np.linspace(1, 0, n) ** 4
    return samples


def save_wav(path, samples):
    with wave.open(str(path), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(RATE)
        stream.writeframes(samples.astype('<i2').tobytes())
    return path


@pytest.fixture
def ffmpeg():
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('Real local FFmpeg/FFprobe required for offline audio encoding checks')


def test_instrumental_loop_is_the_default_contract():
    brief = music_brief()
    assert music_contract(brief) == {'duration_seconds': 60, 'instrumental': True, 'lyrics': '', 'loop': True}
    text = style_text(brief, {'subject': brief['prompt']}, music_contract(brief))
    assert text.startswith('Instrumental, no vocals') and 'loop' in text
    assert 'singing' not in text and 'no intro' not in text


def test_music_text_leaves_out_visual_and_design_notes():
    spec = {'subject': 'calm office theme, felt piano', 'appearance': ['Commit: 설치 확정음 (placement confirmation)'],
            'constraints': ['round silhouette'], 'style': ['lo-fi']}
    music = music_contract(music_brief())
    for text in (style_text({}, spec, music), ace_caption({}, spec, music)):
        assert '설치' not in text and 'silhouette' not in text and 'lo-fi' in text
    assert music_text_parts(spec)[1] == ['Commit: 설치 확정음 (placement confirmation)', 'round silhouette']


@pytest.mark.parametrize('settings', [{'lyrics': '[Verse]\nla la'}, {'instrumental': False}, {'duration_seconds': 5},
                                      {'duration_seconds': 301}, {'tempo_bpm': 300}, {'mood': ''}, {'unknown': 1}])
def test_invalid_music_settings_are_rejected(settings):
    with pytest.raises(ValueError):
        validate(music_brief(**settings))


def test_vocals_require_explicit_lyrics_and_settings_are_bgm_only():
    assert validate(music_brief(instrumental=False, lyrics='[Chorus]\nhome again'))
    sfx = make(asset_id='hit', output_class='SFX', prompt='metal hit')
    sfx['bgm'] = {'duration_seconds': 10}
    with pytest.raises(ValueError, match='only supported for BGM'):
        validate(sfx)
    brief = music_brief()
    brief['audio'] = {'duration_seconds': 10}
    with pytest.raises(ValueError, match='not the SFX audio contract'):
        validate(brief)


def test_bgm_is_experimental_and_never_auto_routed():
    registry = load_registry(ROOT)
    assert registry['audio_ace_music_flash_bgm']['status'] == 'EXPERIMENTAL'
    assert registry['audio_ace_music_flash_bgm']['selection'] == 'explicit_only'
    explicit = music_brief()
    explicit['workflow_preferences'].update(id='audio_ace_music_flash_bgm', allow_experimental=True)
    assert route(explicit, registry)['selected_workflow'] == 'audio_ace_music_flash_bgm'
    assert registry['audio_yue2_bgm']['status'] == 'EXPERIMENTAL'
    assert registry['audio_yue2_bgm']['output_class'] == 'BGM'
    brief = music_brief()
    with pytest.raises(ValueError, match='automatic routing requires ACTIVE'):
        route(brief, registry)
    brief['workflow_preferences'].update(id='audio_yue2_bgm')
    with pytest.raises(ValueError, match='EXPERIMENTAL requires explicit opt-in'):
        route(brief, registry)
    brief['workflow_preferences']['allow_experimental'] = True
    assert route(brief, registry)['selected_workflow'] == 'audio_yue2_bgm'
    brief['negative_prompt'] = 'vocals'
    with pytest.raises(ValueError, match='capabilities'):
        route(brief, registry)


def test_bgm_does_not_route_to_sfx_and_sfx_does_not_route_to_bgm():
    registry = load_registry(ROOT)
    sfx = make(asset_id='hit', output_class='SFX', prompt='metal hit')
    assert route(sfx, registry)['selected_workflow'] == 'audio_stable_audio_3_medium'
    brief = music_brief()
    brief['workflow_preferences'].update(id='audio_stable_audio_3_medium', allow_experimental=True)
    with pytest.raises(ValueError, match='output_class mismatch'):
        route(brief, registry)


def check_graph_against_object_info(fixture, workflow_file):
    """Every node input against a read-only object_info capture, dynamic combo keys included."""
    info = json.loads((ROOT / 'tests/fixtures' / fixture).read_text(encoding='utf-8'))['nodes']
    workflow = json.loads((ROOT / 'config/workflows' / workflow_file).read_text(encoding='utf-8'))
    graph = workflow['api_prompt']
    for node_id, node in graph.items():
        schema = info[node['class_type']]['inputs']
        required = {k for k, v in schema.items() if v['section'] == 'required'}
        assert required <= set(node['inputs']), node_id
        for name, value in node['inputs'].items():
            if '.' in name:  # COMFY_DYNAMICCOMBO_V3 sub-input of the chosen option
                combo, sub = name.split('.', 1)
                spec = schema[combo]['dynamic_options'][node['inputs'][combo]][sub]
            else:
                spec = schema[name]
            if isinstance(value, list):
                source = graph[value[0]]
                assert value[1] < len(info[source['class_type']]['output']), (node_id, name)
                continue
            if 'options' in spec:
                assert value in spec['options'], (node_id, name)
            if 'min' in spec:
                assert spec['min'] <= value <= spec['max'], (node_id, name)
    return info, workflow, graph


def test_workflow_matches_captured_comfy_object_info():
    info, workflow, graph = check_graph_against_object_info('comfy_object_info_yue2_bgm.json', 'audio_yue2_bgm.json')
    assert {graph[b['node']]['class_type'] for b in workflow['bindings'].values()} == {'YuE2GenerateMusic', 'KSampler', 'SaveAudio'}
    assert workflow['bindings']['abc'] == {'node': '25', 'input': 'abc', 'required': True}
    assert workflow['models']['checkpoints'] == ['yue2_3b_int8_convrot.safetensors']
    # Duration bounds of the Brief fit inside the node limits.
    assert info['YuE2GenerateMusic']['inputs']['max_duration']['max'] >= 300
    _, plan, plan_graph = check_graph_against_object_info('comfy_object_info_yue2_bgm.json', 'audio_yue2_bgm_plan.json')
    assert plan['output_nodes'] == ['14'] and plan_graph['14']['class_type'] == 'PreviewAny'
    # Planner and renderer use the same mode, as the template wires one mode widget to both.
    assert plan_graph['24']['inputs']['mode'] == graph['25']['inputs']['mode'] == 'full'


def test_ace_workflow_matches_captured_comfy_object_info():
    info, workflow, graph = check_graph_against_object_info('comfy_object_info_ace_music_flash_bgm.json',
                                                            'audio_ace_music_flash_bgm.json')
    assert workflow['models']['checkpoints'] == ['ace_music_v1_flash_int8_convrot.safetensors']
    assert graph['7']['inputs']['plan_mode'] == 'use supplied plan' and graph['7']['inputs']['plan_mode.plan'] == ['6', 1]
    assert graph['7']['inputs']['abc'] == ['6', 0] and graph['8']['inputs']['seconds'] == ['7', 1]
    assert (graph['10']['inputs']['steps'], graph['10']['inputs']['cfg'], graph['10']['inputs']['sampler_name']) == (15, 1.0, 'ab3')
    # Caption, lyrics and duration reach the planner and the music node from one primitive each.
    for name, node in (('prompt', '2'), ('lyrics', '3'), ('duration_seconds', '4')):
        assert workflow['bindings'][name]['node'] == node
        assert graph['6']['inputs'][{'prompt': 'caption', 'lyrics': 'lyrics', 'duration_seconds': 'duration'}[name]] == [node, 0]
    assert {workflow['bindings'][k]['node'] for k in ('seed', 'music_seed', 'sampler_seed')} == {'6', '7', '10'}
    assert info['TextEncodeAceMusicFlash']['inputs']['duration']['max'] >= 300


def test_seam_check_passes_continuous_loop_and_fails_click_or_fade():
    assert seam_check(tone()[:, None] / 32768, RATE)['status'] == 'PASS'
    click = seam_check(tone(extra_quarter=True)[:, None] / 32768, RATE)
    assert click['status'] == 'FAIL' and 'discontinuity' in click['reasons'][0]
    faded = seam_check(tone(fade=True)[:, None] / 32768, RATE)
    assert faded['status'] == 'FAIL' and faded['loop_end_sample'] == RATE * 10


def test_bgm_qa_records_loudness_loop_point_and_reports_bad_seam(tmp_path, ffmpeg):
    music = music_contract(music_brief())
    music['duration_seconds'] = 10
    report = analyze_bgm(save_wav(tmp_path / 'loop.wav', tone()), music)
    assert report['status'] == 'PASS' and report['loop']['loop_start_sample'] == 0
    assert -30 < report['loudness']['integrated_lufs'] < -8
    assert report['vocals']['detected'] == 'NOT_CHECKED_LISTENING_REQUIRED'
    bad = analyze_bgm(save_wav(tmp_path / 'fade.wav', tone(fade=True)), music)
    assert bad['status'] == 'NEEDS_REVIEW' and bad['reasons'] == []
    assert any('near-silent' in line for line in bad['warnings'])
    one_shot = analyze_bgm(tmp_path / 'fade.wav', {**music, 'loop': False})
    assert one_shot['status'] == 'PASS' and one_shot['loop'] == {'requested': False}
    clipped = analyze_bgm(save_wav(tmp_path / 'clip.wav', np.clip(tone() * 8, -32768, 32767)), music)
    assert 'Clipped sample fraction exceeds limit' in clipped['reasons']


@pytest.fixture
def box(tmp_path, monkeypatch, ffmpeg):
    calls = []
    source = tmp_path / 'fixture.flac'
    def make_source(samples):
        wav = save_wav(tmp_path / 'fixture.wav', samples)
        subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-i', str(wav), '-c:a', 'flac', str(source)], check=True, capture_output=True)
    make_source(tone())
    def fake_workflow(config, **kwargs):
        calls.append(kwargs)
        folder = kwargs['output_dir']
        folder.mkdir()
        target = folder / 'original.flac'
        shutil.copyfile(source, target)
        (folder / 'generation.json').write_text(json.dumps({'status': 'COMPLETED', 'prompt_id': 'SYNTHETIC_FIXTURE_ONLY', 'seed': 1, 'generation_parameters': kwargs['workflow_inputs']}))
        return [target]
    monkeypatch.setattr(bgm, 'run_workflow', fake_workflow)
    def fake_plan(config, *, style, lyrics, seed, directory):
        calls.append({'plan': True, 'prompt': style, 'lyrics': lyrics, 'seed': seed})
        (directory / 'plan_generation.json').write_text(json.dumps({'status': 'COMPLETED', 'prompt_id': 'SYNTHETIC_FIXTURE_ONLY'}))
        return SCORE.read_text(encoding='utf-8')
    monkeypatch.setattr(bgm, 'plan_score', fake_plan)
    def execute(workflow_name='audio_yue2_bgm', **settings):
        run = tmp_path / 'fixture_project' / 'forest'
        run.mkdir(parents=True)
        brief = music_brief(**{'duration_seconds': 10, **settings})
        brief['project_id'] = 'fixture_project'
        manifest = {'project_id': 'fixture_project', 'asset_id': 'forest', 'output_class': 'BGM', 'game_ready': False, 'outputs': [],
                    'qa_results': [], 'pipeline_steps': [], 'workflow': {'id': workflow_name, 'hash': 'SYNTHETIC_FIXTURE'}}
        (run / 'run_manifest.json').write_text(json.dumps(manifest))
        bgm.run(brief, {'workflow_name': workflow_name}, None, run, manifest, 7)
        return run, brief, manifest
    return execute, calls, make_source, tmp_path


def test_one_attempt_receipt_and_review_template(box):
    execute, calls, _, _ = box
    run, _, manifest = execute()
    path, receipt, _ = validate_receipt(run)
    plan, render = calls
    assert plan['plan'] and receipt['attempts'] == 1 and receipt['fallback'] == 'NONE'
    # Instrumental: tag-only lyrics in both stages, and the renderer gets the score with no Vocal notes.
    assert plan['lyrics'] == render['workflow_inputs']['lyrics'] == '[Verse]\n\n[Chorus]'
    assert plan['prompt'] == render['prompt'] and render['prompt'].startswith('Instrumental, no vocals')
    assert set(render['workflow_inputs']) == {'duration_seconds', 'lyrics', 'sampler_seed', 'abc'}
    assert parse(render['workflow_inputs']['abc']).voices['Vocal'].notes == []
    # A 10 s loop renders the 4 bars after the planner's intro, not the first 10 s of a 64 s plan.
    assert receipt['score'] == {'planner': 'audio_yue2_bgm_plan', 'transfer': 'VOCAL_TO_INS', 'nominal_seconds': 11.163,
                                'window': {'method': 'BAR_WINDOW', 'first_bar': 13, 'end_bar': 17, 'planned_bars': 23}}
    assert len(parse(render['workflow_inputs']['abc']).voices['Ins'].bars) == 4
    roles = {a['role'] for a in receipt['artifacts']}
    assert {'SCORE_PLAN_ABC', 'SCORE_PLAN_EVIDENCE', 'SCORE_RENDER_ABC', 'SCORE_TRANSFER', 'ORIGINAL_FLAC', 'PCM_WAV'} == roles
    assert (run / '005_score/score_render.abc').read_text(encoding='utf-8') == render['workflow_inputs']['abc']
    assert receipt['sent_text']['prompt'] == render['prompt']
    assert receipt['status'] == manifest['status'] == 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED'
    assert not receipt['game_ready'] and not manifest['game_ready']
    assert receipt['loop_point'] == {'method': 'WHOLE_FILE', 'loop_start_sample': 0, 'loop_end_sample': RATE * 10,
                                     'loop_start_seconds': 0.0, 'loop_end_seconds': 10.0}
    template = json.loads((path.parent / 'listening_review_template.json').read_text())
    assert template['status'] == 'REVIEW_REQUIRED' and template['listened'] is False
    assert set(template['checks']) == set(CHECKS) and all(v is None for v in template['checks'].values())
    with pytest.raises(FileExistsError):
        bgm.run(music_brief(duration_seconds=10), {'workflow_name': 'audio_yue2_bgm'}, None, run, manifest, 7)
    assert len(calls) == 2
    (run / '005_score/score_render.abc').write_text('tampered', encoding='utf-8')
    with pytest.raises(ValueError, match='EVIDENCE_CHANGED'):
        validate_receipt(run)


def test_vocal_song_keeps_the_planned_melody(box):
    execute, calls, _, _ = box
    run, _, _ = execute(instrumental=False, lyrics='[Chorus]\nhome again')
    plan, render = calls
    assert plan['lyrics'] == render['workflow_inputs']['lyrics'] == '[Chorus]\nhome again'
    assert 'no vocals' not in render['prompt']
    sung = parse(render['workflow_inputs']['abc']).voices['Vocal'].notes
    planned = [[s - 13 * 32, p, d] for s, p, d in parse(SCORE.read_text(encoding='utf-8')).voices['Vocal'].notes]
    assert sum(n in planned for n in sung) == 7 and len(sung) == 9  # two notes clipped at the window edges
    assert validate_receipt(run)[1]['score']['transfer'] == 'NONE'


def test_plan_shorter_than_the_request_stops_before_render(box):
    execute, calls, _, tmp_path = box
    with pytest.raises(ValueError, match='BGM_SCORE_TOO_SHORT'):
        execute(duration_seconds=120)
    assert [c.get('plan') for c in calls] == [True]
    assert json.loads((tmp_path / 'fixture_project/forest/020_audio/bgm_receipt.json').read_text())['status'] == 'FAILED'


def test_unparseable_score_stops_before_audio(box, monkeypatch):
    execute, calls, _, tmp_path = box
    def broken_plan(config, *, directory, **kwargs):
        (directory / 'plan_generation.json').write_text('{}')
        return 'X:1\nT:\nnot a native score'
    monkeypatch.setattr(bgm, 'plan_score', broken_plan)
    with pytest.raises(ValueError, match='YUE2_SCORE_INVALID'):
        execute()
    receipt = json.loads((tmp_path / 'fixture_project/forest/020_audio/bgm_receipt.json').read_text())
    assert receipt['status'] == 'FAILED' and calls == []


def test_ace_music_flash_renders_in_one_graph_with_empty_lyrics(box):
    execute, calls, _, _ = box
    run, _, manifest = execute(workflow_name='audio_ace_music_flash_bgm', mood='calm', tempo_bpm=90)
    (render,) = calls
    assert render['workflow_name'] == 'audio_ace_music_flash_bgm'
    assert render['workflow_inputs'] == {'duration_seconds': 10, 'lyrics': '', 'music_seed': 7, 'sampler_seed': 7}
    caption = render['prompt']
    assert caption.startswith('calm forest exploration theme, harp and flute.') and '90 BPM.' in caption
    assert 'no vocals' in caption and 'loop' in caption
    receipt = validate_receipt(run)[1]
    assert receipt['music_model'] == 'ace_music_flash' and 'score' not in receipt
    assert not (run / '005_score').exists()


def test_unknown_music_workflow_never_dispatches(box):
    execute, calls, _, _ = box
    with pytest.raises(ValueError, match='BGM_WORKFLOW_UNSUPPORTED'):
        execute(workflow_name='audio_stable_audio_3_medium')
    assert calls == []


def test_non_loop_template_omits_seam_item(box):
    execute, _, _, _ = box
    run, _, _ = execute(loop=False)
    template = json.loads((run / '020_audio/listening_review_template.json').read_text())
    assert 'loop_seam_inaudible' not in template['checks']
    assert validate_receipt(run)[1]['loop_point'] is None


def test_open_seam_is_reported_and_the_candidate_stays(box):
    execute, calls, make_source, _ = box
    make_source(tone(fade=True))
    run, _, manifest = execute()
    assert manifest['status'] == 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED' and manifest['qa_results'][0]['status'] == 'NEEDS_REVIEW'
    validate_receipt(run)
    assert (run / '020_audio/listening_review_template.json').exists()
    assert len(calls) == 2


def test_silent_track_preserves_receipt_and_blocks_review(box):
    execute, calls, make_source, tmp_path = box
    make_source(tone() * 0)
    with pytest.raises(ValueError, match='QA failed.*Silent'):
        execute()
    run = tmp_path / 'fixture_project/forest'
    receipt = json.loads((run / '020_audio/bgm_receipt.json').read_text())
    assert receipt['status'] == 'FAILED' and not receipt['game_ready']
    assert not (run / '020_audio/listening_review_template.json').exists()
    assert (run / '010_generation/original.flac').exists()
    with pytest.raises(ValueError, match='not technically passing'):
        validate_receipt(run)
    assert len(calls) == 2  # one plan and one render: a single attempt, no retry


def test_invalid_contract_never_dispatches(box, monkeypatch):
    execute, calls, _, _ = box
    with pytest.raises(ValueError):
        execute(lyrics='[Verse]\nunexpected vocals')
    assert calls == []


def test_listening_review_is_explicit_immutable_and_never_game_ready(box):
    execute, _, _, _ = box
    run, _, _ = execute()
    folder = run / '020_audio'
    review = json.loads((folder / 'listening_review_template.json').read_text())
    review.update(listened=True, reviewed_by='SYNTHETIC_TEST', reason='synthetic hold only', outcome='PASS',
                  checks={key: True for key in CHECKS} | {'no_unwanted_vocals': False})
    with pytest.raises(ValueError, match='explicit listening'):
        record_review(run, review, listened=False)
    with pytest.raises(ValueError, match='conflicts'):
        record_review(run, review, listened=True)
    review['outcome'] = 'HOLD'
    record = json.loads(record_review(run, review, listened=True).read_text())
    assert record['status'] == 'AUDIO_LISTENING_REVIEW_HOLD' and record['game_ready'] is False
    with pytest.raises(FileExistsError):
        record_review(run, review, listened=True)


def test_tampered_wav_blocks_review(box):
    execute, _, _, _ = box
    run, _, _ = execute()
    wav = run / '020_audio/forest.wav'
    wav.write_bytes(wav.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='CHANGED'):
        validate_receipt(run)


def test_cli_builds_bgm_brief_without_generation(monkeypatch, capsys):
    from assetpipe import cli
    captured = {}
    monkeypatch.setattr(cli, 'create', lambda brief, *args: captured.setdefault('brief', brief) and 'manifest')
    assert cli.main(['--root', str(ROOT), 'create', '--type', 'bgm', '--prompt', 'tavern theme', '--duration', '90',
                     '--mood', 'cozy', '--tempo-bpm', '96', '--workflow', 'audio_yue2_bgm', '--allow-experimental']) == 0
    assert captured['brief']['bgm'] == {'duration_seconds': 90, 'mood': 'cozy', 'tempo_bpm': 96}
    assert cli.main(['--root', str(ROOT), 'create', '--type', 'sfx', '--prompt', 'hit', '--no-loop']) == 1
    assert 'only supported for BGM' in capsys.readouterr().err


def test_mcp_duration_extends_existing_field_for_bgm(tmp_path):
    from integrations.mcp.tools.adapter import Adapter
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')], 'output_root': str(tmp_path / 'out')}))
    result = Adapter(config).build_brief(request_text='boss battle theme, orchestral', output_class='BGM', duration_seconds=120)
    assert result['brief']['output_class'] == 'BGM' and result['brief']['bgm'] == {'duration_seconds': 120}
