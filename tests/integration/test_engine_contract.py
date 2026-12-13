"""E7: every result_v1 path through the registered readers, by Python call only.

Synthetic records and local codecs. Each output type is read normally, after tampering, after a
failure and as a record written before execution.json existed. Reading never calls a provider,
never writes an approval and never changes a byte on disk.
"""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe import results
from assetpipe.factory.executor import execute_file
from assetpipe.factory.provenance import fingerprint
from assetpipe.manifests import write
from assetpipe.paths import RootResolver
from assetpipe.results import readers
from tests.unit.test_factory_execution import box as factory_box  # noqa: F401  (fixture)
from tests.unit.test_image_delivery_contract import box as image_box, png  # noqa: F401  (fixture)
from tests.unit.test_motion_delivery_contract import build, job_run, rewrite_engine  # noqa: F401  (fixture)
from tests.unit.test_motion_package import case  # noqa: F401  (fixture)
from tests.unit.test_pixel_delivery_contract import run as pixel_run, set_status  # noqa: F401  (fixture)
from tests.unit.test_result_contract import OWNER_CLASS
from tests.unit.test_sfx_rfxgen import lab, make_rfx  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
ENGINE = results.load_cases(ROOT / 'docs/factory/asset-engine/cases.json')['engine']


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def snapshot(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob('*')) if p.is_file()}


@pytest.fixture
def summarize(tmp_path, monkeypatch):
    """Summaries with every generator entry point forbidden and the whole test folder byte-compared."""
    def forbidden(*args, **kwargs):
        raise AssertionError('Reading a result must not call a generator')

    def call(path, kind, root, **verification):
        with monkeypatch.context() as patch:
            for target in ('assetpipe._ported.comfy_bridge.runner.run_workflow',
                           'assetpipe.providers.video.executor.execute_prepared',
                           'assetpipe.pipelines.create', 'assetpipe.pipelines.nonpixel_image.run',
                           'assetpipe.factory.executor.execute_file', 'assetpipe.factory.motion.run_job',
                           'assetpipe.pipelines.pixel_static.approval.approve_static',
                           'assetpipe.pixel.motion64.approve_animation', 'assetpipe.pixel.motion64.submit_video'):
                patch.setattr(target, forbidden)
            before = snapshot(tmp_path)
            result = readers.summarize(path, kind=kind, resolver=RootResolver([root], base=root), **verification)
            assert snapshot(tmp_path) == before
        results.validate_result(result)
        assert result['game_ready'] is False
        return result
    return call


def state(result):
    return result['execution'], result['review'], (result['blocked_reason'] or {}).get('code')


# ---- the documented cases ----------------------------------------------------------

@pytest.mark.parametrize('row', ENGINE, ids=[row['id'] for row in ENGINE])
def test_every_engine_case_holds(row):
    result = results.classify(row['raw_status'], OWNER_CLASS[row['owner']], row['evidence'])
    results.validate_result(result)
    want = row['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])
    assert result['artifacts'] == []  # a status and evidence alone never yield a file


def test_one_reader_per_kind_and_no_guessing_from_file_names(image_box, summarize):
    assert set(results._READERS) == set(results.KINDS) == set(readers.READERS)
    value, _, _ = image_box.portrait()
    path = image_box.save(value)
    assert state(summarize(path, 'STATIC_RUN', image_box.root))[:2] == ('COMPLETED', 'HUMAN_REQUIRED')
    for kind in ('AUDIO_RUN', 'MOTION_JOB', 'PIXEL64_BUILD', 'VARIANT', 'FACTORY_RECEIPT'):
        assert state(summarize(path, kind, image_box.root)) == ('UNKNOWN', 'NOT_ELIGIBLE', 'UNVERIFIED_RECORD')
    with pytest.raises(ValueError):
        readers.summarize(path, kind='run_manifest.json', resolver=image_box.resolver)


# ---- image ------------------------------------------------------------------------

def test_image_normal_tampered_failed_and_legacy(image_box, summarize):
    value, raw, out = image_box.portrait()
    path = image_box.save(value)
    assert not (image_box.run / 'execution.json').exists()  # a record from before execution.json
    normal = summarize(path, 'STATIC_RUN', image_box.root)
    assert state(normal) == ('COMPLETED', 'HUMAN_REQUIRED', None)
    assert {row['usage'] for row in normal['artifacts']} == {'CANDIDATE', 'REVIEW_ONLY'}
    assert state(summarize(path, 'STATIC_RUN', image_box.root, expected_sha256='0' * 64)) == (
        'BLOCKED', 'NOT_ELIGIBLE', 'HASH_MISMATCH')
    png(out, color=(1, 2, 3, 255))
    assert summarize(path, 'STATIC_RUN', image_box.root)['execution'] == 'BLOCKED'
    bad = png(image_box.run / '010_generation/009_bad.png')
    failed = image_box.manifest(status='FAILED', qa=None, rejected_outputs=[bad])
    result = summarize(image_box.save(failed), 'STATIC_RUN', image_box.root)
    assert state(result)[:2] == ('FAILED', 'NOT_ELIGIBLE') and {row['usage'] for row in result['artifacts']} == {'DIAGNOSTIC'}
    unfinished = summarize(image_box.save(image_box.manifest(status='RUNNING')), 'STATIC_RUN', image_box.root)
    assert (unfinished['execution'], unfinished['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])
    outside = summarize(image_box.outside / 'elsewhere.json', 'STATIC_RUN', image_box.root)
    assert state(outside) == ('BLOCKED', 'NOT_ELIGIBLE', 'OUTSIDE_ROOT')


def test_pixel_still_review_states_are_not_promoted(pixel_run, summarize):
    root = pixel_run
    path = root / 'run_manifest.json'
    for status, gate, review in (('PIXEL_GATE_REVIEW_REQUIRED', 'NEEDS_REVIEW', 'TECHNICAL_REQUIRED'),
                                 ('RESOLUTION_REVIEW_REQUIRED', 'PASS', 'RESOLUTION_REQUIRED')):
        set_status(root, status, gate)
        result = summarize(path, 'STATIC_RUN', root)
        assert state(result) == ('COMPLETED', review, None)
        assert {row['usage'] for row in result['artifacts']} == {'REVIEW_ONLY'}
    set_status(root, 'FAILED', 'FAIL')  # an older failed run still lists its image under outputs
    result = summarize(path, 'STATIC_RUN', root)
    assert result['execution'] == 'FAILED' and {row['usage'] for row in result['artifacts']} <= {'DIAGNOSTIC'}
    assert not (root / 'approval_record.json').exists()


# ---- audio ------------------------------------------------------------------------

def test_audio_normal_tampered_failed_and_legacy(lab, summarize):
    _, run, _ = lab.create(make_rfx(lab.tmp / 'library/ui_confirm.rfx', seed=4242))
    path = run / 'run_manifest.json'
    normal = summarize(path, 'AUDIO_RUN', lab.tmp)
    assert state(normal) == ('COMPLETED', 'LISTENING_REQUIRED', None) and normal['next_actions'] == ['REQUEST_LISTENING']
    assert state(summarize(path, 'STATIC_RUN', lab.tmp)) == ('UNKNOWN', 'NOT_ELIGIBLE', 'UNVERIFIED_RECORD')
    # The same run without its execution record reads like a run made before the record existed.
    record = run / 'execution.json'
    if record.exists():
        kept = record.read_bytes()
        record.unlink()
        legacy = summarize(path, 'AUDIO_RUN', lab.tmp)
        assert state(legacy) == state(normal) and legacy['artifacts'] == normal['artifacts']
        record.write_bytes(kept)
    wav = run / '010_generation/ui_confirm.wav'
    data = bytearray(wav.read_bytes())
    data[-1] ^= 1
    wav.write_bytes(bytes(data))
    assert state(summarize(path, 'AUDIO_RUN', lab.tmp)) == ('BLOCKED', 'NOT_ELIGIBLE', 'OUTPUT_DAMAGED')
    calls = len(lab.calls())
    lab.tool(mode='silent')
    _, failed, _ = lab.create(make_rfx(lab.tmp / 'b.rfx'), 'silent')
    result = summarize(failed / 'run_manifest.json', 'AUDIO_RUN', lab.tmp)
    assert state(result)[:2] == ('FAILED', 'NOT_ELIGIBLE') and len(lab.calls()) == calls + 1
    lab.tool(executable=False)
    _, missing, _ = lab.create(make_rfx(lab.tmp / 'c.rfx'), 'no_tool')
    result = summarize(missing / 'run_manifest.json', 'AUDIO_RUN', lab.tmp)
    assert (result['execution'], result['next_actions'], result['dispatch']) == ('BLOCKED', ['CHECK_ENVIRONMENT'], 'NOT_SENT')
    assert len(lab.calls()) == calls + 1


# ---- video ------------------------------------------------------------------------

def test_pixel64_animation_normal_tampered_failed_and_approved(build, summarize):
    run = build('attack', (0, 1, 2, 3), durations_ms=[100, 100, 300, 100])
    path = run / 'animation_manifest.json'
    assert not (run / 'execution.json').exists()
    normal = summarize(path, 'PIXEL64_BUILD', run.parent)
    assert state(normal) == ('COMPLETED', 'HUMAN_REQUIRED', None)
    assert [row['role'] for row in normal['artifacts']][-5:] == ['SHEET', 'GODOT', 'PHASER', 'TIMING', 'REPORT']
    assert state(summarize(path, 'MOTION_JOB', run.parent)) == ('UNKNOWN', 'NOT_ELIGIBLE', 'UNVERIFIED_RECORD')
    assert not (run / 'animation_approval.json').exists()
    rewrite_engine(run, loop=True)
    assert state(summarize(path, 'PIXEL64_BUILD', run.parent)) == ('FAILED', 'NOT_ELIGIBLE', 'FINAL_GATE_FAILED')
    rewrite_engine(run)
    assert summarize(path, 'PIXEL64_BUILD', run.parent)['review'] == 'HUMAN_REQUIRED'
    (run / '050_engine/attack.tres').write_text('changed', encoding='utf-8')
    assert state(summarize(path, 'PIXEL64_BUILD', run.parent)) == ('BLOCKED', 'NOT_ELIGIBLE', 'OUTPUT_DAMAGED')
    write(path, {**read(path), 'status': 'FAILED', 'error': 'synthetic'})
    assert summarize(path, 'PIXEL64_BUILD', run.parent)['execution'] == 'FAILED'


def test_motion_job_normal_tampered_and_failed(case, summarize):
    root, output, receipt, plan = job_run(case)
    normal = summarize(receipt, 'MOTION_JOB', root, expected_sha256=fingerprint(receipt), plan_sha256=plan['plan_sha256'])
    assert state(normal) == ('COMPLETED', 'HUMAN_REQUIRED', None) and normal['dispatch'] == 'NOT_SENT'
    assert {row['usage'] for row in normal['artifacts']} == {'CANDIDATE'}
    assert state(summarize(receipt, 'PIXEL64_BUILD', root)) == ('UNKNOWN', 'NOT_ELIGIBLE', 'UNVERIFIED_RECORD')
    (output / 'exports/placement.json').write_text('{}', encoding='utf-8')
    assert state(summarize(receipt, 'MOTION_JOB', root)) == ('BLOCKED', 'NOT_ELIGIBLE', 'OUTPUT_DAMAGED')
    write(receipt, {**read(receipt), 'status': 'FAILED', 'error': 'synthetic'})
    assert summarize(receipt, 'MOTION_JOB', root)['execution'] == 'FAILED'


# ---- Factory receipts ------------------------------------------------------------

def factory_run(box, monkeypatch, status, line='NONPIXEL'):
    """One synthetic Factory attempt whose run manifest carries ``status``."""
    import assetpipe.pipelines as pipelines
    root, prepare, calls, *_ = box
    path, *_ = prepare(line)

    def generate(brief, root, output, seed, **kwargs):
        calls.append(seed)
        output.mkdir()
        image = output / 'image.png'
        Image.new('RGBA', (8, 8), (200, 30, 30, 255)).save(image)
        manifest = {'schema_version': 1, 'project_id': brief['project_id'], 'asset_id': brief['asset_id'],
                    'output_class': brief['output_class'], 'game_ready': False, 'status': status,
                    'outputs': [str(image)], 'generation': {}, 'timestamps': {'started': 'a', 'finished': 'b'},
                    'qa_results': [{'step': 'basic_image_qa', 'status': 'PASS', 'path': str(image),
                                    'sha256': fingerprint(image), 'reasons': []}]}
        write(output / 'run_manifest.json', manifest)
        return output / 'run_manifest.json'
    monkeypatch.setattr(pipelines, 'create', generate)
    receipt = execute_file(path, root, authorize_generation=True, seed=7)
    return root, receipt, calls


def test_factory_receipt_reports_the_run_not_the_receipt_label(factory_box, monkeypatch, summarize):
    root, receipt, calls = factory_run(factory_box, monkeypatch, 'CANDIDATE_READY_REVIEW_REQUIRED')
    assert read(receipt)['status'] == 'CANDIDATE_REVIEW_REQUIRED'
    result = summarize(receipt, 'FACTORY_RECEIPT', root)
    assert state(result) == ('COMPLETED', 'HUMAN_REQUIRED', None) and result['engine_status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    assert [(row['role'], row['usage']) for row in result['artifacts']] == [('IMAGE', 'CANDIDATE')]
    image = Path(result['artifacts'][0]['path'])
    png(image, color=(1, 2, 3, 255))
    assert state(summarize(receipt, 'FACTORY_RECEIPT', root)) == ('BLOCKED', 'NOT_ELIGIBLE', 'OUTPUT_DAMAGED')
    assert calls == [7]  # one reserved attempt; reading reserved or spent nothing more
    assert sorted(p.name for p in (root / 'workspace/factory_budget').iterdir()) == ['b' * 32]


@pytest.mark.parametrize('status,line,expected', [
    ('RESOLUTION_REVIEW_REQUIRED', 'PIXEL64', ('COMPLETED', 'RESOLUTION_REQUIRED', None)),
    ('PIXEL_GATE_REVIEW_REQUIRED', 'PIXEL64', ('COMPLETED', 'TECHNICAL_REQUIRED', None)),
    ('SYNTHETIC_REVIEW_REQUIRED', 'NONPIXEL', ('UNKNOWN', 'NOT_ELIGIBLE', 'UNKNOWN_STATUS')),
    ('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL', ('UNKNOWN', 'NOT_ELIGIBLE', 'UNKNOWN_STATUS'))])
def test_factory_receipt_never_promotes_a_pending_or_unlisted_state(factory_box, monkeypatch, summarize, status, line, expected):
    root, receipt, _ = factory_run(factory_box, monkeypatch, status, line)
    assert read(receipt)['status'] == 'CANDIDATE_REVIEW_REQUIRED'  # the adapter's label is unchanged
    result = summarize(receipt, 'FACTORY_RECEIPT', root)
    assert state(result) == expected
    assert not any(row['usage'] in ('CANDIDATE', 'APPROVED_FOR_SCOPE') for row in result['artifacts'])


def test_failed_and_unfinished_factory_receipts(factory_box, monkeypatch, summarize):
    import assetpipe.pipelines as pipelines
    root, prepare, calls, *_ = factory_box
    path, *_ = prepare('NONPIXEL')

    def fail(*args, **kwargs):
        calls.append('attempt')
        raise RuntimeError('synthetic failure C:/private/path')
    monkeypatch.setattr(pipelines, 'create', fail)
    with pytest.raises(RuntimeError):
        execute_file(path, root, authorize_generation=True, seed=7)
    receipt = root / 'workspace/factory_budget' / ('b' * 32) / 'execution.json'
    result = summarize(receipt, 'FACTORY_RECEIPT', root)
    assert state(result)[:2] == ('FAILED', 'NOT_ELIGIBLE') and 'private' not in json.dumps(result)
    # A receipt that stopped mid-dispatch is unconfirmed: reconcile only, never send again.
    write(receipt, {**read(receipt), 'status': 'DISPATCH_STARTED'})
    result = summarize(receipt, 'FACTORY_RECEIPT', root)
    assert (result['execution'], result['next_actions'], result['dispatch']) == ('UNKNOWN', ['RECONCILE_ONLY'], 'ATTEMPTED')
    write(receipt, {**read(receipt), 'status': 'RESERVED'})
    assert summarize(receipt, 'FACTORY_RECEIPT', root)['dispatch'] == 'NOT_SENT'
    assert calls == ['attempt']


def test_factory_receipt_refuses_a_manifest_rewritten_under_the_same_status(factory_box, monkeypatch, summarize):
    root, receipt, _ = factory_run(factory_box, monkeypatch, 'CANDIDATE_READY_REVIEW_REQUIRED')
    manifest_path = RootResolver([root], base=root)(read(receipt)['manifest_path'])
    manifest = read(manifest_path)
    other = png(manifest_path.parent / 'other.png', color=(0, 255, 0, 255))
    # Same status, self-consistent QA row, but another file than the one the receipt recorded.
    manifest['outputs'] = [str(other)]
    manifest['qa_results'] = [{'step': 'basic_image_qa', 'status': 'PASS', 'path': str(other),
                               'sha256': fingerprint(other), 'reasons': []}]
    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
    result = summarize(receipt, 'FACTORY_RECEIPT', root)
    assert state(result) == ('BLOCKED', 'NOT_ELIGIBLE', 'BUNDLE_INVALID') and result['artifacts'] == []
