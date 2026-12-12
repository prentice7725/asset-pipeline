"""E4: Pixel64 master, edit and approval results. Synthetic masters and records only."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe.manifests import write
from assetpipe.paths import RootResolver
from assetpipe.pipelines import pixel_static
from assetpipe.pipelines.pixel_static import approval
from assetpipe.pixel import agent_edit as agent, transparent
from assetpipe.results import load_cases, validate_result
from assetpipe.results.pixel import read_edit_session, read_pixel_run
from tests.unit.test_pixel_agent_edit import META, REVIEW, make_run, paint, step

ROOT = Path(__file__).resolve().parents[2]
CASES = {row['id']: row for row in load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='E4')['engine']}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(root):
    return {str(p.relative_to(root)): digest(p) for p in sorted(Path(root).rglob('*')) if p.is_file()}


def expect(case_id, result):
    validate_result(result)
    want = CASES[case_id]['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])
    assert result['engine_status'] == CASES[case_id]['raw_status']


@pytest.fixture
def run(tmp_path):
    (tmp_path / 'run').mkdir()
    return make_run(tmp_path / 'run')


def resolver(run):
    return RootResolver([run], base=run)


def summary(run, **kwargs):
    return read_pixel_run(run / 'run_manifest.json', resolver=resolver(run), **kwargs)


def set_status(run, status, gate, **extra):
    manifest = read(run / 'run_manifest.json')
    manifest.update(status=status, pipeline_steps=[{'step': 'pixel_gate', 'status': gate}],
                    outputs=[str(run / 'export.png')], **extra)
    write(run / 'run_manifest.json', manifest)


def deliver(master, folder):
    transparent.make_transparent(master, folder, created_by='test')
    write(folder / 'aseprite_roundtrip.json', {'status': 'PASS', 'synthetic': True})
    return folder / 'transparent.png'


# ---- run states --------------------------------------------------------------------

def test_technical_review_offers_no_approval_and_no_candidate(run):
    set_status(run, 'PIXEL_GATE_REVIEW_REQUIRED', 'NEEDS_REVIEW')
    result = summary(run)
    expect('pixel_review', result)
    assert result['technical_qa'] == 'NEEDS_REVIEW'
    assert [(a['role'], a['usage']) for a in result['artifacts']] == [('IMAGE', 'REVIEW_ONLY')]
    assert 'CHECK_TARGET_IMPORT' not in result['next_actions'] and 'REQUEST_HUMAN_REVIEW' not in result['next_actions']
    # An approval file dropped next to a run that is still under technical review changes nothing.
    write(run / 'approval_record.json', {'status': 'APPROVED_STATIC_MASTER'})
    assert summary(run)['review'] == 'TECHNICAL_REQUIRED'
    with pytest.raises(ValueError):
        approval.approve_static(run, **REVIEW)


def test_resolution_review_is_review_only_and_not_a_finished_delivery(run):
    out = deliver(run / 'export.png', run / '070_transparent')
    preview = run / '070_transparent/review_preview.png'
    Image.new('RGBA', (8, 8)).save(preview)
    set_status(run, 'RESOLUTION_REVIEW_REQUIRED', 'PASS',
               transparent_delivery={'output': str(out), 'preview': str(preview)})
    result = summary(run)
    expect('size_review', result)
    assert {(a['role'], a['usage']) for a in result['artifacts']} == {
        ('IMAGE', 'REVIEW_ONLY'), ('TRANSPARENT_DELIVERY', 'REVIEW_ONLY'), ('PREVIEW', 'REVIEW_ONLY')}
    assert summary(run, role='TRANSPARENT_DELIVERY')['review'] == 'RESOLUTION_REQUIRED'
    with pytest.raises(ValueError):  # order: resolution selection and export come before approval
        approval.approve_static(run, **REVIEW)


def test_failed_gate_image_is_diagnostic_for_new_and_legacy_runs(run):
    set_status(run, 'FAILED', 'FAIL')  # legacy shape: the failed PNG is still listed in outputs
    legacy = summary(run)
    validate_result(legacy)
    assert (legacy['execution'], legacy['review'], legacy['technical_qa']) == ('FAILED', 'NOT_ELIGIBLE', 'FAIL')
    assert [(a['role'], a['usage']) for a in legacy['artifacts']] == [('IMAGE', 'DIAGNOSTIC')]
    assert read(run / 'run_manifest.json')['outputs'] == [str(run / 'export.png')]  # reading isolates, never rewrites
    set_status(run, 'FAILED', 'FAIL', generation={'rejected_outputs': [str(run / 'export.png')]})
    manifest = read(run / 'run_manifest.json')
    manifest['outputs'] = []
    write(run / 'run_manifest.json', manifest)
    assert [(a['role'], a['usage']) for a in summary(run)['artifacts']] == [('IMAGE', 'DIAGNOSTIC')]
    # A status that claims a candidate while the last gate failed is still a failure.
    set_status(run, 'EXPORT_READY_REVIEW_REQUIRED', 'FAIL')
    assert summary(run)['execution'] == 'FAILED'


def test_new_failed_run_lists_no_candidate_output(tmp_path, monkeypatch):
    source = tmp_path / 'candidate.png'
    Image.new('RGBA', (64, 64), 'white').save(source)
    monkeypatch.setattr(pixel_static, 'analyze_image', lambda *a, **k: {'status': 'FAIL', 'reasons': {'failure': ['x']}})
    monkeypatch.setattr(pixel_static, 'write_report', lambda *a, **k: None)
    monkeypatch.setattr(pixel_static, 'refine_image', lambda candidate, out, **k: (
        out.mkdir(parents=True), Image.open(candidate).save(out / 'refined.png')))

    class Config:
        root = tmp_path

        def section(self, name):
            return {'quantize_to_budget': False}

    manifest = {'qa_results': [], 'pipeline_steps': [], 'outputs': [], 'generation': {}}
    brief = {'constraints': {'resolution': [64, 64], 'palette': []}}
    with pytest.raises(ValueError, match='Pixel Gate failed'):
        pixel_static.process_candidate(source, brief, Config(), tmp_path / 'out', manifest)
    assert manifest['outputs'] == []
    assert manifest['generation']['rejected_outputs'] == [str(tmp_path / 'out/030_refiner/refined.png')]
    assert manifest['pipeline_steps'][-1] == {'step': 'pixel_gate', 'status': 'FAIL'}


def test_export_ready_master_is_a_candidate_until_a_person_approves(run):
    result = summary(run)
    assert (result['execution'], result['review'], result['next_actions']) == (
        'COMPLETED', 'HUMAN_REQUIRED', ['REQUEST_HUMAN_REVIEW'])
    assert [(a['role'], a['usage'], a['sha256']) for a in result['artifacts']] == [
        ('OPAQUE_MASTER', 'CANDIDATE', digest(run / 'export.png'))]
    before = snapshot(run)
    path = approval.approve_static(run, **REVIEW)
    approved = summary(run)
    assert (approved['review'], approved['next_actions'], approved['game_ready']) == (
        'APPROVED_FOR_SCOPE', ['CHECK_TARGET_IMPORT'], False)
    assert [(a['role'], a['usage']) for a in approved['artifacts']] == [('OPAQUE_MASTER', 'APPROVED_FOR_SCOPE')]
    assert {k: v for k, v in snapshot(run).items() if k != path.name} == before
    # Only the opaque master was approved: a transparent request is blocked, the master stays approved.
    asked = summary(run, role='TRANSPARENT_DELIVERY')
    assert (asked['execution'], asked['blocked_reason']['code']) == ('BLOCKED', 'MISSING_ARTIFACT')
    assert summary(run)['review'] == 'APPROVED_FOR_SCOPE'
    # One changed byte of the approved master invalidates everything.
    (run / 'export.png').write_bytes((run / 'export.png').read_bytes() + b' ')
    changed = summary(run)
    assert (changed['execution'], changed['review'], changed['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])


def test_approved_delivery_covers_exactly_the_recorded_bytes(run):
    out = deliver(run / 'export.png', run / '070_transparent')
    approval.approve_static(run, transparent=out, **REVIEW)
    result = summary(run, role='TRANSPARENT_DELIVERY')
    assert [(a['role'], a['usage'], a['sha256']) for a in result['artifacts']] == [
        ('TRANSPARENT_DELIVERY', 'APPROVED_FOR_SCOPE', digest(out))]
    assert summary(run)['artifacts'][0]['role'] == 'OPAQUE_MASTER'
    out.write_bytes(out.read_bytes() + b' ')
    assert summary(run)['blocked_reason']['code'] == 'INVALID_APPROVAL'


@pytest.mark.parametrize('change', [{'reviewed_by': ''}, {'aseprite_reviewed': False}, {'status': 'APPROVED'},
                                    {'approved_export_sha256': '0' * 64}, {'source_manifest_sha256': '0' * 64}])
def test_invalid_or_unauthorized_approval_blocks(run, change):
    path = approval.approve_static(run, **REVIEW)
    write(path, {**read(path), **change})
    result = summary(run)
    assert (result['execution'], result['review'], result['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])
    assert result['blocked_reason']['code'] == 'INVALID_APPROVAL'


# ---- approval is written once --------------------------------------------------------

def test_first_approval_is_never_replaced(run):
    path = approval.approve_static(run, **REVIEW)
    original = path.read_bytes()
    assert approval.approve_static(run, **REVIEW) == path and path.read_bytes() == original  # same request
    out = deliver(run / 'export.png', run / '070_transparent')
    for changed in (dict(REVIEW, reason='다른 사유'), dict(REVIEW, reviewed_by='other'), dict(REVIEW, transparent=out)):
        with pytest.raises(ValueError, match='STATIC_APPROVAL_CONFLICT'):
            approval.approve_static(run, **changed)
        assert path.read_bytes() == original
    assert approval.validate_approval(run / 'export.png', path)['status'] == 'APPROVED_STATIC_MASTER'
    assert not list(run.glob('.approval_record.json.*'))


def test_legacy_approval_record_is_not_overwritten(run):
    legacy = run / 'approval_record.json'
    write(legacy, {'status': 'APPROVED_STATIC_MASTER', 'approved_export': str(run / 'export.png')})
    original = legacy.read_bytes()
    with pytest.raises(ValueError, match='STATIC_APPROVAL_CONFLICT'):
        approval.approve_static(run, **REVIEW)
    assert legacy.read_bytes() == original
    assert summary(run)['blocked_reason']['code'] == 'INVALID_APPROVAL'  # hash-only records are not enough


def test_existing_consumers_still_accept_the_first_approval(run):
    # Compatibility: everything that remembered the first record's hash keeps validating it.
    path = approval.approve_static(run, **REVIEW)
    sha = digest(path)
    report = step(run)
    edited = approval.approve_static(run, edit_reports=[report], **REVIEW)
    assert digest(path) == sha and edited.parent == report.parent
    assert approval.validate_static_master_approval(run / 'export.png', path)['status'] == 'APPROVED_STATIC_MASTER'
    assert approval.validate_static_master_approval(read(report)['output'], edited)['status'] == 'APPROVED_EDITED_STATIC_MASTER'


# ---- edit sessions -------------------------------------------------------------------

def session_summary(run, folder, **kwargs):
    return read_edit_session(folder, resolver=resolver(run), **kwargs)


def test_edited_master_candidate_then_approved_with_delivery_in_one_approval(run):
    report = step(run)
    folder, master = report.parent, Path(read(report)['output'])
    candidate = session_summary(run, folder)
    assert (candidate['review'], candidate['dispatch']) == ('HUMAN_REQUIRED', 'NOT_APPLICABLE')
    assert [(a['role'], a['usage']) for a in candidate['artifacts']] == [
        ('OPAQUE_MASTER', 'CANDIDATE'), ('PREVIEW', 'REVIEW_ONLY')]
    # Order: close the edit, cut the transparent copy from the edited master, then one approval.
    out = deliver(master, run / 'delivery')
    before = snapshot(run)
    path = approval.approve_static(run, edit_reports=[report], transparent=out, **REVIEW)
    assert {k: v for k, v in snapshot(run).items() if not k.endswith('approval_record.json')} == before
    result = session_summary(run, folder)
    expect('approved_edit', result)
    assert [(a['role'], a['usage']) for a in result['artifacts']] == [
        ('OPAQUE_MASTER', 'APPROVED_FOR_SCOPE'), ('PREVIEW', 'REVIEW_ONLY')]
    shipped = session_summary(run, folder, role='TRANSPARENT_DELIVERY')
    assert [(a['role'], a['usage'], a['sha256']) for a in shipped['artifacts'][:1]] == [
        ('TRANSPARENT_DELIVERY', 'APPROVED_FOR_SCOPE', digest(out))]
    # The approved session is not overwritten to add or change a delivery afterwards.
    original = path.read_bytes()
    with pytest.raises(FileExistsError):
        approval.approve_static(run, edit_reports=[report], **REVIEW)
    assert path.read_bytes() == original
    # The base run stays an unapproved candidate; the edit approval does not leak onto it.
    assert summary(run)['review'] == 'HUMAN_REQUIRED'


def test_delivery_cut_from_the_unedited_master_is_blocked(run):
    report = step(run)
    wrong = deliver(run / 'export.png', run / 'delivery')  # cut from the base, not the edited master
    with pytest.raises(ValueError):
        approval.approve_static(run, edit_reports=[report], transparent=wrong, **REVIEW)
    assert not (report.parent / 'approval_record.json').exists()
    path = approval.approve_static(run, edit_reports=[report], **REVIEW)
    record = read(path)
    record['delivery'] = approval.validate_delivery(run / 'export.png', wrong)
    write(path, record)  # a record that claims the wrong delivery anyway
    result = session_summary(run, report.parent, role='TRANSPARENT_DELIVERY')
    expect('wrong_delivery', result)
    assert result['blocked_reason']['code'] == 'DELIVERY_SOURCE_MISMATCH' and result['artifacts'] == []


@pytest.mark.parametrize('case', ['open_result', 'closed_no_report', 'no_report_hash', 'no_open_hash'])
def test_interrupted_session_is_incomplete_and_never_reused(run, case):
    folder = agent.begin(run, **META)
    file = paint(folder)
    if case == 'open_result':
        (folder / 'result').mkdir()
        (folder / 'result/edited.png').write_bytes(file.read_bytes())
    elif case == 'no_open_hash':
        (folder / 'open_hash.json').unlink()
    else:
        agent.finish(folder, file)
        (folder / 'report_hash.json').unlink()
        if case == 'closed_no_report':
            (folder / 'edit_report.json').unlink()
    assert agent.session_state(folder)['state'] == 'INCOMPLETE_SESSION'
    before = snapshot(run)
    result = session_summary(run, folder)
    validate_result(result)
    assert (result['execution'], result['review'], result['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])
    assert result['blocked_reason'] == {'code': 'INCOMPLETE_SESSION', 'stage': 'EDIT_SESSION',
                                        'detail': result['blocked_reason']['detail']}
    with pytest.raises(ValueError, match='INCOMPLETE_SESSION|열린 세션'):
        agent.finish(folder, file)
    with pytest.raises((ValueError, OSError)):
        agent.begin(run, from_report=folder / 'edit_report.json', **META)
    with pytest.raises((ValueError, OSError)):
        approval.approve_static(run, edit_reports=[folder / 'edit_report.json'], **REVIEW)
    kept = {k: v for k, v in snapshot(run).items() if '080_agent_edit' not in k or '01_fix' in k}
    assert kept == before  # the source and the interrupted session's files are preserved
    assert digest(run / 'export.png') == read(folder / 'session.json')['source_sha256']
    fresh = agent.begin(run, **META)  # a new session is the only way forward
    assert fresh != folder and fresh.name == '02_fix'


def test_session_states_open_failed_and_tampered(run):
    folder = agent.begin(run, **META)
    assert agent.session_state(folder) == {'state': 'OPEN', 'reasons': []}
    opened = session_summary(run, folder)
    assert (opened['execution'], opened['artifacts']) == ('UNKNOWN', [])
    with pytest.raises(ValueError):
        agent.finish(folder, folder / 'work/edit.png')  # nothing changed: gate fails, session closes
    failed = session_summary(run, folder)
    assert (failed['execution'], failed['review']) == ('FAILED', 'NOT_ELIGIBLE')
    assert agent.session_state(folder)['state'] == 'CLOSED'

    report = step(run)
    assert session_summary(run, report.parent)['review'] == 'HUMAN_REQUIRED'
    report.write_bytes(report.read_bytes() + b' ')  # the report changes after the session closed
    tampered = session_summary(run, report.parent)
    assert (tampered['execution'], tampered['blocked_reason']['code'], tampered['artifacts']) == (
        'BLOCKED', 'OUTPUT_DAMAGED', [])


def test_edit_session_follows_a_changed_base_run(run):
    report = step(run)
    approval.approve_static(run, edit_reports=[report], **REVIEW)
    (run / 'export.png').write_bytes((run / 'export.png').read_bytes() + b' ')
    result = session_summary(run, report.parent)
    assert (result['execution'], result['blocked_reason']['code']) == ('BLOCKED', 'SOURCE_TAMPERED')
    with pytest.raises(ValueError):
        read_edit_session(run, resolver=resolver(run))  # not a session folder
