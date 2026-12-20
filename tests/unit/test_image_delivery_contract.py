"""E3: NONPIXEL_IMAGE and reference-edit result readers. Synthetic files and fake CLIs only."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

import assetpipe.pipelines as pipelines
from assetpipe import portrait_delivery
from assetpipe.brief import make
from assetpipe.factory.variant import plan_variant, run_variant
from assetpipe.paths import RootResolver
from assetpipe.pipelines import nonpixel_image
from assetpipe.providers.comfyui import ComfyUIProvider
from assetpipe.results import load_cases, validate_result
from assetpipe.results.images import read_static_run, read_variant
from tests.unit.test_identity_variant import lab  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
CASES = {row['id']: row for row in load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='E3')['engine']}
MASK = 'LOCAL_MASK_UNIFORM_CONTAIN'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def png(path, size=(8, 8), color=(200, 30, 30, 255), mode='RGBA'):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, color if mode == 'RGBA' else color[:3]).save(path)
    return path


def snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, digest(p)) for p in sorted(root.rglob('*')) if p.is_file()}


def expect(case_id, result):
    validate_result(result)
    want = CASES[case_id]['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])


@pytest.fixture
def box(tmp_path):
    root = tmp_path / '작업 공간'
    run = root / 'runs' / 'run a'
    run.mkdir(parents=True)

    def manifest(status=None, outputs=(), qa='PASS', **generation):
        value = {'schema_version': 1, 'output_class': 'NONPIXEL_IMAGE', 'status': status or CASES['valid_portrait']['raw_status'],
                 'outputs': [str(p) for p in outputs], 'generation': {k: [str(p) for p in v] for k, v in generation.items()},
                 'qa_results': [{'step': 'basic_image_qa', 'status': qa, 'path': str(p), 'sha256': digest(p), 'reasons': []}
                                for p in outputs] if qa else [],
                 'timestamps': {'started': 'a', 'finished': 'b'}, 'game_ready': False}
        return value

    def save(value):
        path = run / 'run_manifest.json'
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    def portrait(operation=MASK):
        raw = png(run / '010_generation/001_raw.png', (16, 16), mode='RGB')
        out = png(run / '020_delivery/0/portrait.png')
        value = manifest(outputs=[out], raw_outputs=[raw])
        value['portrait_delivery'] = [{'operation': operation, 'source': str(raw), 'source_sha256': digest(raw),
                                       'output_sha256': digest(out), 'human_review': 'REVIEW_REQUIRED'}]
        return value, raw, out

    return type('Box', (), {'root': root, 'run': run, 'manifest': staticmethod(manifest), 'save': staticmethod(save),
                            'portrait': staticmethod(portrait), 'outside': tmp_path,
                            'resolver': RootResolver([root], base=root)})


# ---- static run reader -----------------------------------------------------------

def test_valid_portrait_returns_delivery_as_candidate_and_source_for_review(box):
    value, raw, out = box.portrait()
    path = box.save(value)
    before = snapshot(box.root)
    result = read_static_run(path, resolver=box.resolver)
    expect('valid_portrait', result)
    assert [(a['id'], a['role'], a['usage']) for a in result['artifacts']] == [
        ('delivery-0', 'TRANSPARENT_DELIVERY', 'CANDIDATE'), ('source-0', 'SOURCE', 'DIAGNOSTIC')]
    assert result['artifacts'][0]['sha256'] == digest(out) and result['artifacts'][1]['sha256'] == digest(raw)
    assert result['technical_qa'] == 'PASS' and result['dispatch'] == 'UNKNOWN'  # legacy run: no dispatch record
    assert snapshot(box.root) == before
    # The opaque source is never offered as the image candidate of a transparent delivery.
    assert read_static_run(path, resolver=box.resolver, role='IMAGE')['blocked_reason']['code'] == 'MISSING_ARTIFACT'
    assert read_static_run(path, resolver=box.resolver, role='SOURCE')['execution'] == 'BLOCKED'


def test_opaque_resize_delivery_is_an_image(box):
    value, _, _ = box.portrait('LOCAL_RESIZE_SAME_ASPECT')
    result = read_static_run(box.save(value), resolver=box.resolver)
    assert [(a['role'], a['usage']) for a in result['artifacts']] == [('IMAGE', 'CANDIDATE'), ('SOURCE', 'DIAGNOSTIC')]


def test_two_images_without_identifier_are_ambiguous(box):
    files = [png(box.run / '010_generation/001_a.png'), png(box.run / '010_generation/002_b.png', color=(1, 2, 3, 255))]
    for order in (files, files[::-1]):
        path = box.save(box.manifest(outputs=order))
        result = read_static_run(path, resolver=box.resolver)
        expect('ambiguous_png', result)
        assert result['blocked_reason']['code'] == 'AMBIGUOUS_ARTIFACT' and result['artifacts'] == []
        assert result['engine_status'] == CASES['ambiguous_png']['raw_status']
    chosen = read_static_run(path, resolver=box.resolver, artifact_id='image-0')
    assert chosen['review'] == 'CANDIDATE' and chosen['artifacts'][0]['path'] == str(files[1])


def test_single_image_candidate_and_recorded_hash(box):
    image = png(box.run / '010_generation/001_a.png')
    path = box.save(box.manifest(outputs=[image]))
    result = read_static_run(path, resolver=box.resolver)
    assert (result['review'], result['artifacts'][0]['role']) == ('CANDIDATE', 'IMAGE')
    data = bytearray(image.read_bytes())
    data[-1] ^= 1  # one byte differs from the hash the QA report recorded
    image.write_bytes(bytes(data))
    changed = read_static_run(path, resolver=box.resolver)
    assert (changed['execution'], changed['blocked_reason']['code']) == ('BLOCKED', 'HASH_MISMATCH')
    assert changed['artifacts'] == []


def test_delivery_source_or_output_drift_blocks(box):
    for target in ('raw', 'out'):
        value, raw, out = box.portrait()
        path = box.save(value)
        png(raw if target == 'raw' else out, color=(9, 9, 9, 255), mode='RGB' if target == 'raw' else 'RGBA')
        result = read_static_run(path, resolver=box.resolver)
        assert (result['execution'], result['review'], result['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])
        assert result['next_actions'] == ['INSPECT_EVIDENCE']
    value, raw, out = box.portrait()
    value['portrait_delivery'] = []
    value['outputs'].append(str(png(box.run / '020_delivery/1/portrait.png')))
    value['portrait_delivery'] = [{'operation': MASK, 'source': str(raw), 'source_sha256': digest(raw),
                                   'output_sha256': digest(out)}]
    assert read_static_run(box.save(value), resolver=box.resolver)['blocked_reason']['code'] == 'OUTPUT_DAMAGED'


def test_failed_run_exposes_rejected_files_as_diagnostics_only(box):
    bad = png(box.run / '010_generation/001_bad.png')
    raw = png(box.run / '010_generation/002_raw.png')
    value = box.manifest(status='FAILED', qa=None, rejected_outputs=[bad], raw_outputs=[raw])
    value['qa_results'] = [{'status': 'FAIL', 'path': str(bad), 'reasons': ['Image resolution differs from brief']}]
    path = box.save(value)
    result = read_static_run(path, resolver=box.resolver)
    validate_result(result)
    assert (result['execution'], result['review'], result['next_actions']) == ('FAILED', 'NOT_ELIGIBLE', ['INSPECT_FAILURE'])
    assert {a['usage'] for a in result['artifacts']} == {'DIAGNOSTIC'} and len(result['artifacts']) == 2
    assert result['technical_qa'] == 'FAIL'
    # A failed check on a finished run is reported; the file stays a candidate for the user to judge.
    value['status'], value['outputs'] = 'CANDIDATE_READY_REVIEW_REQUIRED', [str(bad)]
    judged = read_static_run(box.save(value), resolver=box.resolver)
    assert (judged['execution'], judged['review'], judged['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'FAIL')


def test_output_outside_root_or_run_is_blocked(box):
    away = png(box.outside / 'elsewhere.png')
    result = read_static_run(box.save(box.manifest(outputs=[away], qa=None)), resolver=box.resolver)
    assert (result['execution'], result['blocked_reason']['code']) == ('BLOCKED', 'OUTSIDE_ROOT')
    sibling = png(box.root / 'runs/run b/x.png')
    result = read_static_run(box.save(box.manifest(outputs=[sibling])), resolver=box.resolver)
    assert (result['execution'], result['blocked_reason']['code']) == ('BLOCKED', 'OUTSIDE_RUN')


def test_unfinished_legacy_run_and_other_classes(box):
    path = box.save(box.manifest(status='RUNNING'))
    result = read_static_run(path, resolver=box.resolver)
    assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])
    value = box.manifest()
    value['output_class'] = 'SFX'
    with pytest.raises(ValueError):
        read_static_run(box.save(value), resolver=box.resolver)


# ---- reference preflight ---------------------------------------------------------

def reference_brief(*paths, references=()):
    value = make(asset_id='edit', output_class='NONPIXEL_IMAGE', prompt='fox', reference=str(paths[0]))
    value['source'] = {'type': 'REFERENCE_IMAGE', 'paths': [str(p) for p in paths], 'references': list(references)}
    return value


def test_reference_preflight_rejects_before_any_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(ComfyUIProvider, 'generate', lambda *a, **k: pytest.fail('provider dispatch'))
    monkeypatch.setattr('assetpipe.providers.create_provider', lambda *a, **k: pytest.fail('provider dispatch'))
    good = png(tmp_path / 'ref.png')
    text = tmp_path / 'note.png'
    text.write_text('not an image', encoding='utf-8')
    bmp = tmp_path / 'ref.bmp'
    Image.new('RGB', (4, 4)).save(bmp)
    cases = [(reference_brief(good, good), 'REFERENCE_COUNT_UNSUPPORTED'),
             (reference_brief(good, references=[str(good)]), 'REFERENCE_COUNT_UNSUPPORTED'),
             (reference_brief(tmp_path / 'missing.png'), 'REFERENCE_MISSING'),
             (reference_brief(text), 'REFERENCE_FORMAT_UNSUPPORTED'),
             (reference_brief(bmp), 'REFERENCE_FORMAT_UNSUPPORTED')]
    for value, code in cases:
        manifest = {'generation': {}, 'qa_results': [], 'pipeline_steps': []}
        with pytest.raises(ValueError, match=code):
            nonpixel_image.run(value, {'id': 'w', 'engine': 'comfyui'}, None, tmp_path / 'run', manifest, 1)
        assert manifest == {'generation': {}, 'qa_results': [], 'pipeline_steps': []}
    assert nonpixel_image.preflight_reference(reference_brief(good)) == good
    assert nonpixel_image.preflight_reference(make(asset_id='a', output_class='NONPIXEL_IMAGE', prompt='p')) is None
    assert not (tmp_path / 'run').exists()


# ---- reprocess from a preserved source -------------------------------------------

def test_reprocess_converts_a_preserved_source_into_a_separate_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(ComfyUIProvider, 'generate', lambda *a, **k: pytest.fail('generation'))
    source = png(tmp_path / 'run/010_generation/001_raw.png', (200, 100), mode='RGB')
    failed = tmp_path / 'run/020_delivery/0'
    value = {'operation': portrait_delivery.RESIZE}
    with pytest.raises(ValueError, match='DELIVERY_ASPECT_MISMATCH'):  # the first conversion fails
        portrait_delivery.process(source, [100, 100], value, failed)
    before = snapshot(tmp_path)
    sha = digest(source)
    for directory, code in [(failed, 'REPROCESS_OUTPUT_EXISTS'),
                            (source.parent / 'again', 'REPROCESS_OUTPUT_INSIDE_SOURCE')]:
        with pytest.raises(ValueError, match=code):
            portrait_delivery.reprocess(source, sha, [100, 50], value, directory)
    with pytest.raises(ValueError, match='REPROCESS_SOURCE_CHANGED'):
        portrait_delivery.reprocess(source, '0' * 64, [100, 50], value, tmp_path / 'redo')
    assert snapshot(tmp_path) == before and not (tmp_path / 'redo').exists()
    output, record = portrait_delivery.reprocess(source, sha, [100, 50], value, tmp_path / 'redo', max_file_kb=64)
    assert output.parent == tmp_path / 'redo' and Image.open(output).size == (100, 50)
    assert record['source_sha256'] == sha and record['output_sha256'] == digest(output)
    assert record['status'] == 'COMPLETED_REVIEW_REQUIRED' and record['approval_effect'] == 'NONE'
    after = snapshot(tmp_path)
    assert {k: v for k, v in after.items() if not k.startswith('redo')} == before  # source and failed run untouched
    with pytest.raises(ValueError, match='DELIVERY_ASPECT_MISMATCH'):  # still no stretch or crop
        portrait_delivery.reprocess(source, sha, [100, 100], value, tmp_path / 'redo2')


def test_reprocess_detects_a_source_changed_during_conversion(tmp_path, monkeypatch):
    source = png(tmp_path / 'raw/a.png', (20, 10), mode='RGB')
    real = portrait_delivery.process

    def tampering(path, *args, **kwargs):
        result = real(path, *args, **kwargs)
        png(Path(path), (20, 10), color=(1, 1, 1, 255), mode='RGB')
        return result

    monkeypatch.setattr(portrait_delivery, 'process', tampering)
    with pytest.raises(ValueError, match='REPROCESS_SOURCE_CHANGED'):
        portrait_delivery.reprocess(source, digest(source), [10, 5], {'operation': portrait_delivery.RESIZE},
                                    tmp_path / 'redo')


# ---- reference edit (variant) ----------------------------------------------------

def authorized_run(lab):
    job = lab.job()
    plan = plan_variant(job, lab.root, allowed_roots=lab.roots)
    auth = lab.authorization(plan)
    return run_variant(job, plan['plan_sha256'], auth, lab.root, authorize_generation=True, allowed_roots=lab.roots)


def test_variant_candidate_keeps_parent_bytes_and_status(lab):
    parent_before = (digest(lab.base_manifest), digest(lab.base_image))
    receipt = authorized_run(lab)
    assert (digest(lab.base_manifest), digest(lab.base_image)) == parent_before
    assert json.loads(lab.base_manifest.read_text(encoding='utf-8'))['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    resolver = RootResolver(lab.roots, base=lab.root)
    before = snapshot(lab.root / 'workspace')
    result = read_variant(receipt, resolver=resolver)
    validate_result(result)
    assert (result['execution'], result['review'], result['next_actions']) == (
        'COMPLETED', 'CANDIDATE', ['DECIDE'])  # identity acceptance is not adoption
    assert [(a['role'], a['usage']) for a in result['artifacts']] == [('IMAGE', 'CANDIDATE'), ('SOURCE', 'DIAGNOSTIC')]
    assert result['artifacts'][1]['sha256'] == digest(lab.base_image)
    assert result['dispatch'] == 'ATTEMPTED' and result['technical_qa'] == 'PASS'
    assert snapshot(lab.root / 'workspace') == before and len(lab.calls(lab.grok_dir)) == 1

    # variant_parent_drift: one byte of the parent image changes after the edit.
    data = bytearray(lab.base_image.read_bytes())
    data[-1] ^= 1
    lab.base_image.write_bytes(bytes(data))
    drift = read_variant(receipt, resolver=resolver)
    expect('variant_parent_drift', drift)
    assert drift['blocked_reason']['code'] == 'PARENT_HASH_MISMATCH' and drift['artifacts'] == []
    assert drift['engine_status'] == CASES['variant_parent_drift']['raw_status']
    assert len(lab.calls(lab.grok_dir)) == 1


def test_variant_output_tamper_and_failed_receipt(lab):
    receipt = authorized_run(lab)
    resolver = RootResolver(lab.roots, base=lab.root)
    saved = json.loads(receipt.read_text(encoding='utf-8'))
    output = Path(saved['artifacts'][0]['path'])
    original = output.read_bytes()
    output.write_bytes(original + b'x')
    result = read_variant(receipt, resolver=resolver)
    assert (result['execution'], result['blocked_reason']['code']) == ('BLOCKED', 'OUTPUT_DAMAGED')
    output.write_bytes(original)
    assert read_variant(receipt, resolver=resolver)['review'] == 'CANDIDATE'
    for status, execution_state, action in [('FAILED', 'FAILED', 'INSPECT_FAILURE'),
                                            ('DISPATCH_STARTED', 'UNKNOWN', 'RECONCILE_ONLY'),
                                            ('RESERVED', 'UNKNOWN', 'RECONCILE_ONLY')]:
        receipt.write_text(json.dumps({**saved, 'status': status}), encoding='utf-8')
        result = read_variant(receipt, resolver=resolver)
        assert (result['execution'], result['next_actions'], result['artifacts']) == (execution_state, [action], [])
    assert result['dispatch'] == 'NOT_SENT'
    receipt.write_text(json.dumps({**saved, 'type': 'OTHER'}), encoding='utf-8')
    with pytest.raises(ValueError):
        read_variant(receipt, resolver=resolver)


def test_edit_that_changes_its_parent_fails_and_spends_the_budget(lab, monkeypatch):
    real = pipelines.create

    def create(*args, **kwargs):
        path = real(*args, **kwargs)
        lab.base_manifest.write_text(lab.base_manifest.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        return path

    monkeypatch.setattr(pipelines, 'create', create)
    job = lab.job()
    plan = plan_variant(job, lab.root, allowed_roots=lab.roots)
    auth = lab.authorization(plan)
    with pytest.raises(ValueError, match='IDENTITY_VARIANT_SOURCE_CHANGED'):
        run_variant(job, plan['plan_sha256'], auth, lab.root, authorize_generation=True, allowed_roots=lab.roots)
    receipt = json.loads((lab.root / 'workspace/factory_budget' / ('a' * 32) / 'variant.json').read_text(encoding='utf-8'))
    assert receipt['status'] == 'FAILED' and 'artifacts' not in receipt
    assert len(lab.calls(lab.grok_dir)) == 1  # one attempt, no retry


def test_review_status_without_a_passing_qa_record_offers_no_candidate(box):
    image = png(box.run / '010_generation/001_a.png')
    path = box.save(box.manifest(outputs=[image], qa=None))  # a review status and a file, but no QA row
    result = read_static_run(path, resolver=box.resolver)
    assert (result['execution'], result['technical_qa'], result['review']) == ('BLOCKED', 'NOT_RUN', 'NOT_ELIGIBLE')
    assert result['blocked_reason']['code'] == 'MISSING_EVIDENCE' and result['artifacts'] == []
    path = box.save(box.manifest(outputs=[image], qa='SKIPPED'))  # a row that is not a pass is not a pass
    assert read_static_run(path, resolver=box.resolver)['blocked_reason']['code'] == 'MISSING_EVIDENCE'
