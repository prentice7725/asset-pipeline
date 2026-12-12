"""합성 마스터와 임시 승인 기록만 사용하는 Pixel64 편집 계약 검사."""
import json
from pathlib import Path
import subprocess

import pytest
from PIL import Image

from assetpipe import api
from assetpipe.cli import main
from assetpipe.manifests import write
from assetpipe.paths import RootResolver
from assetpipe.pixel import agent_edit as agent, edit, ledger, transparent
from assetpipe.pipelines.pixel_static import approval
from assetpipe.pipelines.pixel_animation import preflight
from assetpipe._ported.aseprite_bridge.runner import find_aseprite

META = dict(reason='합성 시험', editor='aseprite-ai-artist', editor_version='0.8.5', created_by='test')
REVIEW = dict(reviewed_by='SYNTHETIC', reason='합성 시험', aseprite_reviewed=True)
BLACK = (0, 0, 0, 255)


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def make_run(root, size=64, alpha=255):
    png = root / 'export.png'
    image = Image.new('RGBA', (size, size), 'white')
    image.paste((0, 0, 0, alpha), (16, 16, 24, 24))
    image.save(png)
    base = root / '050_resolution/resolution_report.json'
    review = root / 'review.json'
    master = root / 'master.aseprite'
    master.write_bytes(b'SYNTHETIC')
    write(base, {'candidates': [dict(logical_height=size, width=size, height=size, image=str(png),
                                     sha256=approval.digest(png), status='AUTO_PASS_REVIEW_REQUIRED')]})
    write(review, dict(status='SELECTED', candidate_status='AUTO_PASS_REVIEW_REQUIRED', reviewed=True,
                       reviewed_by='SYNTHETIC', reason='합성 시험', source_report_sha256=approval.digest(base),
                       selected_resolution=size))
    evidence = {'resolution_report_sha256': approval.digest(base)}
    for key, path in dict(candidate=png, export=png, resolution_review=review, aseprite_master=master).items():
        evidence[key] = str(path)
        evidence[key + '_sha256'] = approval.digest(path)
    write(root / 'run_manifest.json', dict(asset_id='synthetic', output_class='PIXEL_STATIC',
          status='EXPORT_READY_REVIEW_REQUIRED', static_validation=evidence, asset_brief={'constraints': {'palette': []}}))
    return root


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path)


def paint(folder, xy=(15, 16), color=BLACK):
    path = folder / 'work/edit.png'
    with Image.open(path) as image:
        out = image.convert('RGBA')
    out.putpixel(xy, color)
    out.save(path)
    return path


def step(run, prev=None):
    folder = agent.begin(run, from_report=prev, **META)
    result = agent.finish(folder, paint(folder, (15, 17 if prev else 16)))
    assert result['status'] == agent.PASS and result['changed_pixels'] == 1
    assert Image.open(result['review_preview']).size == (1536, 512)
    return folder / 'edit_report.json'


@pytest.mark.parametrize('size,alpha', [(63, 255), (64, 0)])
def test_invalid_source(tmp_path, size, alpha):
    with pytest.raises(ValueError):
        agent.begin(make_run(tmp_path, size, alpha), **META)


@pytest.mark.parametrize('field', META)
def test_metadata(run, field):
    with pytest.raises(ValueError):
        agent.begin(run, **{**META, field: ' '})


def test_unvalidated(run):
    write(run / 'run_manifest.json', {})
    with pytest.raises(ValueError):
        agent.begin(run, **META)


@pytest.mark.parametrize('case', ['same', 'color', 'allowed', 'protected', 'alpha', 'outside', 'source', 'copy', 'size'])
def test_gate_closes_once(run, case):
    folder = agent.begin(run, allowed_rects=[[14, 14, 16, 18]], protected=[[14, 14, 15, 15]], **META)
    file = folder / 'work/edit.png'
    if case == 'outside':
        file = run / 'export.png'
    elif case == 'size':
        Image.new('RGB', (63, 64)).save(file)
    elif case != 'same':
        paint(folder, {'allowed': (9, 9), 'protected': (14, 14)}.get(case, (15, 16)),
              {'color': (255, 0, 0, 255), 'alpha': (0, 0, 0, 0)}.get(case, BLACK))
    if case in ('source', 'copy'):
        (run / 'export.png' if case == 'source' else folder / 'work/source.png').write_bytes(b'changed')
    with pytest.raises(ValueError):
        agent.finish(folder, file)
    report = folder / 'edit_report.json'
    assert read(report)['status'] == 'FAIL' and read(folder / 'session.json')['status'] == 'CLOSED'
    with pytest.raises(ValueError):
        agent.finish(folder, file)
    with pytest.raises(ValueError):
        agent.begin(run, from_report=report, **META)


def test_edited_approval_and_boundary(run):
    base = approval.approve_static(run, **REVIEW)
    original = base.read_bytes()
    a = step(run)
    b = step(run, a)
    master = Path(read(b)['output'])
    with pytest.raises(ValueError):
        approval.approve_static(run, edit_reports=[b], **REVIEW)
    delivery = run / 'delivery'
    transparent.make_transparent(master, delivery, created_by='test')
    write(delivery / 'aseprite_roundtrip.json', {'status': 'PASS', 'synthetic': True})
    path = approval.approve_static(run, edit_reports=[a, b], transparent=delivery / 'transparent.png', **REVIEW)
    assert path.parent == b.parent and base.read_bytes() == original
    assert approval.validate_static_master_approval(master, path)['status'] == 'APPROVED_EDITED_STATIC_MASTER'
    assert main(['pixel64-motion-reference', '--run', str(path.parent), '--output', str(run / 'ref')]) == 0
    with pytest.raises(FileExistsError):
        approval.approve_static(run, edit_reports=[a, b], **REVIEW)
    with pytest.raises(ValueError):
        approval.validate_approval(master, path)
    with pytest.raises(ValueError, match='approval/hash'):
        preflight({'production': dict(static_master=master, approval_record=path, motion_reference='x',
                                      selection='x', direct_profile='x')})
    summary = api.static_approval_summary(run / 'run_manifest.json', RootResolver([run]))
    assert summary['valid'] and summary['edited_static_approvals'][0]['valid']
    inspected = api.inspect_manifest(run / 'run_manifest.json', RootResolver([run]))
    assert inspected['static_approval']['approved_export'] == str(run / 'export.png')
    assert inspected['edited_static_approvals'][0]['approved_export'] == str(master)


@pytest.mark.parametrize('target', ['report', 'master', 'run', 'session', 'export'])
def test_tampering(run, target):
    report = step(run)
    master = Path(read(report)['output'])
    path = approval.approve_static(run, edit_reports=[report], **REVIEW)
    file = dict(report=report, master=master, run=run / 'run_manifest.json',
                session=report.parent / 'session.json', export=run / 'export.png')[target]
    file.write_bytes(file.read_bytes() + b' ')
    with pytest.raises(ValueError):
        approval.validate_static_master_approval(master, path)
    assert not api.static_approval_summary(run / 'run_manifest.json')['edited_static_approvals'][0]['valid']


@pytest.mark.parametrize('mode', ['old', 'masked', 'timed'])
def test_time(run, mode, monkeypatch):
    candidate = run / 'export.png'
    book = run / 'ledger.json'
    ledger.create(book)
    ledger.add_candidate(book, 'a', candidate, path_id='p', brief='b', generation_seconds=50,
                         postprocess_seconds=10, added_by='test')
    reports = []
    if mode == 'timed':
        stamps = iter(['2026-12-12T00:00:00+00:00', '2026-12-12T00:01:30+00:00',
                       '2026-12-12T00:03:00+00:00', '2026-12-12T00:03:30+00:00'])
        monkeypatch.setattr(agent, 'now', lambda: next(stamps))
        a = step(run)
        reports = [a, step(run, a)]
        with pytest.raises(ValueError):
            ledger.record_review(book, 'a', candidate, decision='ADOPTED', edit_minutes=2,
                                 reviewer='test', agent_edit_reports=reports[1:])
    if mode == 'masked':
        spec = run / 'spec.json'
        write(spec, dict(kind=edit.SPEC_KIND, schema_version=1, reason='합성',
                         operations=[dict(op='set_pixels', pixels=[[15, 16, [0, 0, 0]]])]))
        edit.apply_edit(candidate, spec, run / 'mask', created_by='test')
        a = run / 'mask/edit_report.json'
        reports = [a, step(run, a)]
        approval.approve_static(run, edit_reports=reports, **REVIEW)
    ledger.record_review(book, 'a', candidate, decision='ADOPTED', edit_minutes=2, reviewer='test', agent_edit_reports=reports)
    if mode == 'old':
        data = read(book)
        data['schema_version'] = 1
        del data['entries']['a']['review']['agent_edit_reports']
        write(book, data)
    summary = ledger.summarize(book)['p']
    if mode == 'masked':
        assert summary['incomplete_reasons'] == ['AGENT_EDIT_TIME_NOT_MEASURED']
        assert summary['minutes_per_adopted'] is summary['agent_edit_seconds'] is None
    else:
        seconds = sum(read(r)['agent_session_seconds'] for r in reports)
        assert seconds == (120 if mode == 'timed' else 0)
        assert summary['agent_edit_seconds'] == seconds and summary['human_edit_minutes'] == 2
        assert summary['minutes_per_adopted'] == round(3 + seconds / 60, 3)


def test_aseprite(run):
    exe = find_aseprite()
    if not exe:
        pytest.skip('Aseprite 미설치')
    folder = agent.begin(run, **META)
    file = folder / 'work/edit.aseprite'
    subprocess.run([str(exe.path), '--batch', str(paint(folder)), '--save-as', str(file)], check=True, timeout=60)
    result = agent.finish(folder, file, aseprite=True)
    assert result['layers'] == 1 and result['hidden_layers'] == 0
    assert result['gates']['aseprite_roundtrip'] == 'PASS'


def test_folder_collision(run):
    folder = run / '080_agent_edit/01_fix'
    folder.mkdir(parents=True)
    with pytest.raises(FileExistsError):
        agent.begin(run, **META)
    assert not list(folder.iterdir())


def test_cli_palette_and_final_gate(run, capsys):
    path = run / 'run_manifest.json'
    manifest = read(path)
    manifest['gate_palette'] = {'allowed': ['#FFFFFF', '#000000', '#00FF00']}
    write(path, manifest)
    args = ['pixel-agent-edit', 'begin', '--run', str(run), '--reason', '합성 시험', '--editor', META['editor'],
            '--editor-version', META['editor_version'], '--created-by', 'test', '--allowed-rect', '15,16,16,17']
    assert main(args) == 0
    folder = Path(capsys.readouterr().out.strip())
    file = paint(folder, color=(0, 255, 0, 255))
    assert main(['pixel-agent-edit', 'finish', '--session', str(folder), '--edited', str(file)]) == 0
    assert read(folder / 'edit_report.json')['changed_bbox'] == [15, 16, 16, 17]
    palette = run / 'colors.hex'
    palette.write_text('FFFFFF\n000000\nFF0000\n', encoding='utf-8')
    folder = agent.begin(run, palette_file=palette, **META)
    agent.finish(folder, paint(folder, color=(255, 0, 0, 255)))
    with pytest.raises(ValueError, match='Pixel Gate'):
        approval.approve_static(run, edit_reports=[folder / 'edit_report.json'], **REVIEW)


@pytest.mark.parametrize('multiple', [True, False])
def test_layer_visibility_and_frames(run, multiple):
    exe = find_aseprite()
    if not exe:
        pytest.skip('Aseprite 미설치')
    folder = agent.begin(run, **META)
    file = folder / 'work/layers.aseprite'
    script = folder / 'work/layers.lua'
    script.write_text('local s = app.activeSprite\nlocal layer = s:newLayer()\nlayer.isVisible = false\n'
                      + ('s:newEmptyFrame()\n' if multiple else ''), encoding='utf-8')
    subprocess.run([str(exe.path), '--batch', str(paint(folder)), '--script', str(script),
                    '--save-as', str(file)], check=True, timeout=60)
    if multiple:
        with pytest.raises(ValueError, match='단일 프레임'):
            agent.finish(folder, file)
        assert read(folder / 'edit_report.json')['frames'] == 2
    else:
        report = agent.finish(folder, file)
        assert report['layers'] == 2 and report['hidden_layers'] == 1


@pytest.mark.parametrize('action', ['walk', 'idle', 'attack'])
def test_motion64_edited_master(run, action, monkeypatch):
    from assetpipe._ported.config import load_config
    from assetpipe.motion import extractor
    from assetpipe.pixel import motion64

    if not find_aseprite():
        pytest.skip('Aseprite 미설치')
    report = step(run)
    master = Path(read(report)['output'])
    record = approval.approve_static(run, edit_reports=[report], **REVIEW)
    video = run / 'synthetic.mp4'
    video.write_bytes(b'SYNTHETIC')
    selection = run / 'selection.json'
    write(selection, dict(action=action, reviewed_by='SYNTHETIC', frames=[0, 1, 2, 3], fps=8,
                          source_video_sha256=approval.digest(video)))

    def decode(_video, output, last):
        output.mkdir()
        with Image.open(master) as image:
            frame = image.resize((256, 256), Image.NEAREST)
        for i in range(last + 1):
            frame.save(output / f'frame_{i:04d}.png')
        return {'decoded_count': last + 1}

    monkeypatch.setattr(extractor, 'decode_direct_reference', decode)
    folder = run / action
    config = load_config(Path('config/pipeline.yaml').resolve())
    motion64.build_animation(master=master, approval_record=record, video=video, selection_path=selection,
                             output=folder, config=config, asset_id='synthetic')
    motion64.approve_animation(folder, **REVIEW)
    assert motion64.validate_animation_approval(folder)['action'] == action
    report.write_bytes(report.read_bytes() + b' ')
    with pytest.raises(ValueError):
        motion64.validate_animation_approval(folder)


def test_approval_and_ledger_cli(run):
    report = step(run)
    output = read(report)['output']
    assert main(['approve-static', '--run', str(run), '--edit-report', str(report), '--reviewed-by', 'SYNTHETIC',
                 '--reason', '합성 시험', '--aseprite-reviewed']) == 0
    assert approval.validate_edited_approval(output, report.parent / 'approval_record.json')['approved_export'] == output
    book = run / 'ledger.json'
    ledger.create(book)
    ledger.add_candidate(book, 'a', run / 'export.png', path_id='p', brief='b',
                         generation_seconds=1, postprocess_seconds=1, added_by='test')
    assert main(['--root', str(run), 'pixel-ledger', 'review', '--ledger', 'ledger.json', '--candidate', 'export.png',
                 '--id', 'a', '--decision', 'ADOPTED', '--edit-minutes', '0', '--reviewer', 'SYNTHETIC',
                 '--agent-edit-report', str(report.relative_to(run))]) == 0
    assert ledger.summarize(book)['p']['agent_edit_seconds'] == read(report)['agent_session_seconds']


def test_previous_report_modified_during_session(run):
    previous = step(run)
    folder = agent.begin(run, from_report=previous, **META)
    previous.write_bytes(previous.read_bytes() + b' ')
    with pytest.raises(ValueError):
        agent.finish(folder, paint(folder, (15, 17)))
    assert read(folder / 'edit_report.json')['status'] == 'FAIL'
