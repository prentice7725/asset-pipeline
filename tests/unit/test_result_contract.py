"""E1: result_v1 state table and artifact selection (docs/factory/asset-engine/engine.md)."""
import hashlib
import itertools
import json
import random
from pathlib import Path

import pytest

from assetpipe import results
from assetpipe.paths import RootResolver
from assetpipe.results import artifacts, state

CASES = Path(__file__).resolve().parents[2] / 'docs/factory/asset-engine/cases.json'
# The cases omit output_class; the owning card decides which class its fixture stands for.
OWNER_CLASS = {'E1': 'NONPIXEL_IMAGE', 'E2': 'NONPIXEL_IMAGE', 'E3': 'NONPIXEL_IMAGE',
               'E4': 'PIXEL_STATIC', 'E5': 'PIXEL_ANIMATION', 'E6': 'SFX'}
ENGINE = results.load_cases(CASES)['engine']


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, p.read_bytes())
            for p in sorted(Path(root).rglob('*')) if p.is_file()}


# ---- state table -----------------------------------------------------------------

def test_case_file_shape():
    document = results.load_cases(CASES)
    assert document['version'] == 1
    assert len(document['engine']) == 17 and len(document['hosts']) == 11
    assert len({row['id'] for row in document['engine']}) == 17
    assert {row['owner'] for row in document['engine']} == set(OWNER_CLASS)
    assert [row['id'] for row in results.load_cases(CASES, owner='E1')['engine']] == [
        'failed_png', 'unknown_suffix', 'outside_root']


@pytest.mark.parametrize('case', ENGINE, ids=[row['id'] for row in ENGINE])
def test_engine_cases(case):
    result = state.classify(case['raw_status'], OWNER_CLASS[case['owner']], case['evidence'])
    state.validate_result(result)
    expect = case['expect']
    assert result['execution'] == expect['execution']
    assert result['review'] == expect['review']
    assert result['next_actions'][0] == expect['action']
    assert result['game_ready'] is expect['game_ready'] is (expect['review'] == 'ADOPTED')
    assert result['engine_status'] == case['raw_status']
    assert result['artifacts'] == []


def test_classify_does_not_depend_on_case_ids_or_mutate_evidence():
    evidence = {'final_gate': 'PASS', 'dispatch': 'CONFIRMED'}
    before = json.dumps(evidence, sort_keys=True)
    result = state.classify('RESOLUTION_REVIEW_REQUIRED', 'PIXEL_STATIC', evidence)
    assert json.dumps(evidence, sort_keys=True) == before
    assert result == {
        'version': 1, 'execution': 'COMPLETED', 'engine_status': 'RESOLUTION_REVIEW_REQUIRED',
        'technical_qa': 'PASS', 'review': 'CANDIDATE', 'dispatch': 'CONFIRMED',
        'artifacts': [], 'blocked_reason': None,
        'next_actions': ['DECIDE'], 'game_ready': False}
    assert state.classify('RESOLUTION_REVIEW_REQUIRED', 'PIXEL_STATIC', None)['dispatch'] == 'UNKNOWN'


@pytest.mark.parametrize('raw', [
    'NEW_REVIEW_REQUIRED', 'REVIEW_REQUIRED', 'candidate_ready_review_required',
    'CANDIDATE_READY_REVIEW_REQUIRED ', 'XCANDIDATE_READY_REVIEW_REQUIRED', 'APPROVED',
    'COMPLETED', '', None, 7, ['FAILED']])
def test_unlisted_status_is_unknown_not_a_candidate(raw):
    result = state.classify(raw, 'NONPIXEL_IMAGE', {'final_gate': 'PASS', 'approval': 'VALID_FOR_ROLE'})
    assert (result['execution'], result['review']) == ('UNKNOWN', 'NOT_ELIGIBLE')
    assert result['next_actions'] == ['INSPECT_EVIDENCE']
    assert result['engine_status'] == (raw if isinstance(raw, str) else None)


@pytest.mark.parametrize('output_class', [None, 'IMAGE', 'pixel_static', 5])
def test_unknown_output_class_is_unknown(output_class):
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', output_class, {})
    assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['INSPECT_EVIDENCE'])


INTEGRITY = ['contained', 'source_intact', 'outputs_intact', 'parent_hash_matches',
             'delivery_source_matches', 'bundle_valid']
TERMINAL = ['FAILED', 'BLOCKED', 'UNAVAILABLE', 'RUNNING', 'STARTING', 'PIXEL_GATE_REVIEW_REQUIRED',
            'RESOLUTION_REVIEW_REQUIRED', 'EXPORT_READY_REVIEW_REQUIRED',
            'CANDIDATE_READY_REVIEW_REQUIRED', 'CANDIDATE_REVIEW_REQUIRED']


@pytest.mark.parametrize('key,raw', list(itertools.product(INTEGRITY, TERMINAL)))
def test_integrity_violation_outranks_every_status_and_approval(key, raw):
    evidence = {key: False, 'approval': 'VALID_FOR_ROLE', 'live': True, 'final_gate': 'PASS'}
    result = state.classify(raw, 'PIXEL_STATIC', evidence)
    assert (result['execution'], result['review']) == ('BLOCKED', 'NOT_ELIGIBLE')
    assert result['next_actions'] == ['INSPECT_EVIDENCE']
    assert result['blocked_reason']['stage'] == 'INTEGRITY'


@pytest.mark.parametrize('value', [0, None, 'false', 'yes', 1])
def test_integrity_evidence_must_be_boolean(value):
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'contained': value})
    assert result['execution'] in {'BLOCKED', 'UNKNOWN'}
    assert result['review'] == 'NOT_ELIGIBLE'


@pytest.mark.parametrize('matched,code', [(0, 'MISSING_ARTIFACT'), (2, 'AMBIGUOUS_ARTIFACT'),
                                          (3, 'AMBIGUOUS_ARTIFACT')])
def test_role_match_count(matched, code):
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE',
                            {'role': 'IMAGE', 'matched': matched})
    assert result['execution'] == 'BLOCKED' and result['blocked_reason']['code'] == code
    ok = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'role': 'IMAGE', 'matched': 1})
    assert ok['review'] == 'CANDIDATE'


@pytest.mark.parametrize('raw', ['STARTING', 'RUNNING', 'QUEUE_STARTED', 'QUEUED'])
def test_in_flight_needs_liveness_evidence(raw):
    for evidence in ({}, {'live': False}, {'live': None}, {'live': 'true'},
                     {'dispatch': 'CONFIRMED', 'prompt_id': 'p-1'}):
        result = state.classify(raw, 'NONPIXEL_IMAGE', evidence)
        assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])
        assert result['review'] == 'NOT_ELIGIBLE'
    live = state.classify(raw, 'NONPIXEL_IMAGE', {'live': True, 'approval': 'VALID_FOR_ROLE'})
    assert (live['execution'], live['review'], live['next_actions']) == ('RUNNING', 'NOT_ELIGIBLE', ['POLL'])


def test_blocked_actions_and_dispatch():
    blocked = state.classify('BLOCKED', 'NONPIXEL_IMAGE', {'dispatch': 'NOT_SENT'})
    assert (blocked['execution'], blocked['next_actions'], blocked['dispatch']) == (
        'BLOCKED', ['FIX_INPUT'], 'NOT_SENT')
    env = state.classify('BLOCKED', 'NONPIXEL_IMAGE', {'blocked_kind': 'ENVIRONMENT'})
    assert env['next_actions'] == ['CHECK_ENVIRONMENT']
    assert state.classify('UNAVAILABLE', 'BGM', {})['next_actions'] == ['CHECK_ENVIRONMENT']
    assert state.classify('BLOCKED', 'BGM', {'dispatch': 'SENT?'})['dispatch'] == 'UNKNOWN'


@pytest.mark.parametrize('raw', ['PIXEL_GATE_REVIEW_REQUIRED', 'RESOLUTION_REVIEW_REQUIRED',
                                 'EXPORT_READY_REVIEW_REQUIRED', 'CANDIDATE_READY_REVIEW_REQUIRED',
                                 'CANDIDATE_REVIEW_REQUIRED', 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED'])
def test_failed_check_is_shown_but_does_not_hide_the_candidate(raw):
    output_class = 'SFX' if raw.startswith('AUDIO') else 'PIXEL_STATIC'
    result = state.classify(raw, output_class, {'final_gate': 'FAIL', 'listening': 'LISTENED'})
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'FAIL')
    assert result['next_actions'] == ['DECIDE']


def test_failure_keeps_first_cause_and_drops_free_text():
    result = state.classify('FAILED', 'NONPIXEL_IMAGE', {
        'original_error': 'PROVIDER_FAILED', 'generation_json': 'TRUNCATED',
        'stage': 'PROVIDER', 'detail': r'C:\Users\someone\secret token=abc'})
    assert result['blocked_reason']['code'] == 'PROVIDER_FAILED'
    assert result['blocked_reason']['stage'] == 'PROVIDER'
    text = json.dumps(result)
    assert 'someone' not in text and 'token=abc' not in text
    odd = state.classify('FAILED', 'NONPIXEL_IMAGE', {'original_error': r'Traceback C:\x\y.py line 3'})
    assert odd['blocked_reason']['code'] == 'FAILED' and 'Traceback' not in json.dumps(odd)


def test_unknown_gate_value_is_missing_evidence():
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'final_gate': 'MAYBE'})
    assert (result['execution'], result['technical_qa']) == ('UNKNOWN', 'UNKNOWN')
    review = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'final_gate': 'NEEDS_REVIEW'})
    assert (review['review'], review['next_actions'], review['technical_qa']) == ('CANDIDATE', ['DECIDE'], 'NEEDS_REVIEW')


def test_a_valid_older_approval_counts_as_adopted():
    approved = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE',
                              {'approval': 'VALID_FOR_ROLE', 'final_gate': 'PASS'})
    assert (approved['review'], approved['next_actions'], approved['game_ready']) == ('ADOPTED', ['USE'], True)
    for value in ('INVALID', 'APPROVED', True, 'valid_for_role'):
        bad = state.classify('EXPORT_READY_REVIEW_REQUIRED', 'PIXEL_STATIC', {'approval': value})
        assert (bad['execution'], bad['review']) == ('BLOCKED', 'NOT_ELIGIBLE')
        assert bad['blocked_reason']['code'] == 'INVALID_APPROVAL'
    audio = state.classify('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'SFX', {})
    assert audio['review'] == 'CANDIDATE'


def test_listening_notes_leave_a_candidate():
    base = ('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'BGM')
    for listening in (None, 'LISTENED', 'HOLD'):
        evidence = {} if listening is None else {'listening': listening}
        result = state.classify(*base, evidence)
        assert (result['execution'], result['review'], result['next_actions']) == ('COMPLETED', 'CANDIDATE', ['DECIDE'])
    assert state.classify(*base, {'listening': 'PASS'})['execution'] == 'UNKNOWN'
    # Audio status on an image class, or an image status on an audio class, is not a known pair.
    assert state.classify('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {})['execution'] == 'UNKNOWN'
    assert state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'SFX', {})['execution'] == 'UNKNOWN'
    assert state.classify('EXPORT_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE',
                          {'listening': 'LISTENED'})['review'] == 'CANDIDATE'


def test_every_result_is_valid_and_game_ready_only_when_adopted():
    statuses = TERMINAL + ['AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'QUEUED', 'NOPE']
    values = {'final_gate': ['PASS', 'FAIL', 'NEEDS_REVIEW', 'NOT_RUN', None],
              'approval': ['VALID_FOR_ROLE', None], 'live': [True, False, None],
              'listening': ['LISTENED', 'HOLD', None], 'contained': [True, False]}
    for raw, output_class in itertools.product(statuses, ['PIXEL_STATIC', 'SFX']):
        for combo in itertools.product(*values.values()):
            evidence = {k: v for k, v in zip(values, combo) if v is not None}
            result = state.classify(raw, output_class, evidence)
            state.validate_result(result)
            assert result['game_ready'] is (result['review'] == 'ADOPTED')
            if result['review'] == 'ADOPTED':
                assert result['execution'] == 'COMPLETED' and evidence['approval'] == 'VALID_FOR_ROLE'
            if result['execution'] != 'COMPLETED':
                assert result['review'] == 'NOT_ELIGIBLE'
                assert bool(result['blocked_reason']) is (result['execution'] != 'RUNNING')


def test_validate_result_rejects_malformed_documents():
    good = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {})
    for change in ({'game_ready': True}, {'version': 2}, {'execution': 'DONE'}, {'review': 'APPROVED'},
                   {'next_actions': ['RUN_AGAIN']}, {'next_actions': []}, {'dispatch': None},
                   {'technical_qa': 'OK'}, {'blocked_reason': 'text'}, {'artifacts': None},
                   {'extra': 1}, {'engine_status': 3}):
        with pytest.raises(ValueError):
            state.validate_result({**good, **change})
    missing = dict(good)
    del missing['dispatch']
    with pytest.raises(ValueError):
        state.validate_result(missing)


# ---- artifact selection -----------------------------------------------------------

@pytest.fixture
def run(tmp_path):
    root = tmp_path / '허용 루트'
    folder = root / 'runs' / 'run 1'
    folder.mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    return {'root': root, 'folder': folder, 'outside': outside, 'resolver': RootResolver([root], base=root)}


def item(run, name, role, *, data=None, usage='CANDIDATE', bundle_id=None, folder=None, id=None):
    path = (folder or run['folder']) / name
    path.write_bytes(data if data is not None else name.encode())
    return {'id': id or name, 'role': role, 'path': str(path), 'sha256': digest(path),
            'bytes': path.stat().st_size, 'usage': usage, 'bundle_id': bundle_id}


def select(run, items, role, **kwargs):
    return artifacts.select_artifacts(items, role, resolver=run['resolver'], within=[run['folder']], **kwargs)


def blocked(selection, code):
    assert selection['artifacts'] == []
    assert selection['blocked_reason']['code'] == code
    assert selection['blocked_reason']['stage'] == 'ARTIFACT_SELECTION'
    return True


def test_selects_one_verified_role_in_any_order(run):
    items = [item(run, 'final.png', 'IMAGE'), item(run, 'preview.png', 'PREVIEW', usage='DIAGNOSTIC'),
             item(run, 'raw.png', 'SOURCE'), item(run, 'report.json', 'REPORT', usage='DIAGNOSTIC'),
             item(run, 'bad.png', 'IMAGE', usage='DIAGNOSTIC')]
    before = snapshot(run['root'])
    expected = select(run, items, 'IMAGE')
    assert [a['id'] for a in expected['artifacts']] == ['final.png'] and expected['blocked_reason'] is None
    rng = random.Random(7)
    for _ in range(20):
        shuffled = items[:]
        rng.shuffle(shuffled)
        assert select(run, shuffled, 'IMAGE') == expected
    assert snapshot(run['root']) == before  # reading never rewrites a record
    assert expected['artifacts'][0] == items[0] and expected['artifacts'][0] is not items[0]


def test_diagnostic_files_are_not_candidates(run):
    items = [item(run, 'bad.png', 'IMAGE', usage='DIAGNOSTIC'),
             item(run, 'preview.png', 'PREVIEW', usage='DIAGNOSTIC')]
    assert blocked(select(run, items, 'IMAGE'), 'MISSING_ARTIFACT')
    assert blocked(select(run, items, 'PREVIEW'), 'MISSING_ARTIFACT')
    review = select(run, items, 'PREVIEW', usages=('DIAGNOSTIC',))
    assert [a['id'] for a in review['artifacts']] == ['preview.png']
    diagnostic = select(run, items, 'IMAGE', usages=('DIAGNOSTIC',))
    assert diagnostic['artifacts'][0]['usage'] == 'DIAGNOSTIC'


def test_two_files_in_one_role_need_an_identifier(run):
    items = [item(run, 'a.png', 'IMAGE'), item(run, 'b.png', 'IMAGE')]
    for order in (items, items[::-1]):
        assert blocked(select(run, order, 'IMAGE'), 'AMBIGUOUS_ARTIFACT')
        chosen = select(run, order, 'IMAGE', artifact_id='b.png')
        assert [a['id'] for a in chosen['artifacts']] == ['b.png']
    assert blocked(select(run, items, 'IMAGE', artifact_id='c.png'), 'MISSING_ARTIFACT')
    assert blocked(select(run, items + [dict(items[0])], 'IMAGE', artifact_id='b.png'), 'DUPLICATE_ARTIFACT_ID')


def test_single_byte_change_and_size_change_block_selection(run):
    target = item(run, 'final.png', 'IMAGE', data=b'abcdef')
    Path(target['path']).write_bytes(b'abcdeg')
    assert blocked(select(run, [target], 'IMAGE'), 'HASH_MISMATCH')
    Path(target['path']).write_bytes(b'abcdef!')
    assert blocked(select(run, [target], 'IMAGE'), 'SIZE_MISMATCH')
    Path(target['path']).unlink()
    assert blocked(select(run, [target], 'IMAGE'), 'MISSING_FILE')


def test_path_outside_root_or_run_folder_blocks_selection(run):
    out = item(run, 'x.png', 'IMAGE', folder=run['outside'])
    assert blocked(select(run, [out], 'IMAGE'), 'OUTSIDE_ROOT')
    sibling = run['root'] / 'runs' / 'run 2'
    sibling.mkdir()
    other = item(run, 'y.png', 'IMAGE', folder=sibling)
    assert blocked(select(run, [other], 'IMAGE'), 'OUTSIDE_RUN')
    escaped = dict(item(run, 'z.png', 'IMAGE'))
    escaped['path'] = str(run['folder'] / '..' / 'run 2' / 'y.png')
    escaped['sha256'], escaped['bytes'] = other['sha256'], other['bytes']
    assert blocked(select(run, [escaped], 'IMAGE'), 'OUTSIDE_RUN')
    delivery = run['root'] / 'delivery'
    delivery.mkdir()
    shipped = item(run, 'd.png', 'TRANSPARENT_DELIVERY', folder=delivery)
    assert blocked(select(run, [shipped], 'TRANSPARENT_DELIVERY'), 'OUTSIDE_RUN')
    verified = artifacts.select_artifacts([shipped], 'TRANSPARENT_DELIVERY', resolver=run['resolver'],
                                          within=[run['folder'], delivery])
    assert [a['id'] for a in verified['artifacts']] == ['d.png']
    assert blocked(artifacts.select_artifacts([shipped], 'TRANSPARENT_DELIVERY', resolver=run['resolver'],
                                              within=[]), 'OUTSIDE_RUN')
    (delivery / 'sub').mkdir()
    folder = dict(shipped, path=str(delivery / 'sub'), id='folder')
    assert blocked(artifacts.select_artifacts([folder], 'TRANSPARENT_DELIVERY', resolver=run['resolver'],
                                              within=[delivery]), 'MISSING_FILE')


@pytest.mark.parametrize('change', [
    {'role': 'PNG'}, {'usage': 'FINAL'}, {'sha256': 'ABC'}, {'sha256': 'A' * 64}, {'bytes': '6'},
    {'bytes': True}, {'bytes': -1}, {'id': ''}, {'id': 3}, {'path': ''}, {'bundle_id': 4},
    {'extra': 1}])
def test_malformed_item_blocks_the_whole_selection(run, change):
    good = item(run, 'final.png', 'IMAGE')
    other = item(run, 'report.json', 'REPORT')
    assert blocked(select(run, [other, {**good, **change}], 'REPORT'), 'INVALID_ARTIFACT')
    missing = dict(good)
    del missing['bundle_id']
    assert blocked(select(run, [missing], 'IMAGE'), 'INVALID_ARTIFACT')
    assert blocked(select(run, [good], 'PNG'), 'INVALID_REQUEST')
    assert blocked(select(run, 'final.png', 'IMAGE'), 'INVALID_ARTIFACT')


def test_bundle_returns_every_requested_role_or_nothing(run):
    bundle = [item(run, 'sheet.png', 'SHEET', bundle_id='walk'),
              item(run, 'timing.json', 'TIMING', bundle_id='walk'),
              item(run, 'f2.png', 'FRAME', bundle_id='walk'),
              item(run, 'f1.png', 'FRAME', bundle_id='walk'),
              item(run, 'godot.tres', 'GODOT', bundle_id='walk'),
              item(run, 'other.png', 'SHEET', bundle_id='idle')]
    roles = ['SHEET', 'TIMING', 'FRAME']
    expected = select(run, bundle, roles, bundle_id='walk')
    assert [a['id'] for a in expected['artifacts']] == ['sheet.png', 'timing.json', 'f1.png', 'f2.png']
    rng = random.Random(3)
    for _ in range(20):
        shuffled = bundle[:]
        rng.shuffle(shuffled)
        assert select(run, shuffled, roles, bundle_id='walk') == expected
    assert blocked(select(run, bundle, roles), 'INVALID_REQUEST')  # a bundle is named, never guessed
    assert blocked(select(run, bundle, ['SHEET', 'PHASER'], bundle_id='walk'), 'INCOMPLETE_BUNDLE')
    assert blocked(select(run, bundle, ['SHEET', 'SHEET'], bundle_id='walk'), 'INVALID_REQUEST')
    assert blocked(select(run, bundle, roles, bundle_id='run'), 'INCOMPLETE_BUNDLE')
    twice = bundle + [item(run, 'sheet2.png', 'SHEET', bundle_id='walk')]
    assert blocked(select(run, twice, roles, bundle_id='walk'), 'AMBIGUOUS_ARTIFACT')
    Path(bundle[3]['path']).write_bytes(b'F1.png')  # one frame changes, same length
    assert blocked(select(run, bundle, roles, bundle_id='walk'), 'HASH_MISMATCH')
    assert select(run, bundle, 'SHEET', artifact_id='other.png')['artifacts'][0]['bundle_id'] == 'idle'


def test_describe_measures_the_current_file_only(run):
    path = run['folder'] / 'final.png'
    path.write_bytes(b'pixels')
    before = snapshot(run['root'])
    row = artifacts.describe('final', 'IMAGE', path, 'CANDIDATE', resolver=run['resolver'], within=[run['folder']])
    assert row == {'id': 'final', 'role': 'IMAGE', 'path': str(run['resolver'](path)),
                   'sha256': hashlib.sha256(b'pixels').hexdigest(), 'bytes': 6,
                   'usage': 'CANDIDATE', 'bundle_id': None}
    assert snapshot(run['root']) == before
    with pytest.raises(artifacts.ArtifactError) as error:
        artifacts.describe('final', 'IMAGE', path, 'CANDIDATE', resolver=run['resolver'],
                           within=[run['folder']], expected_sha256='0' * 64)
    assert error.value.code == 'HASH_MISMATCH'
    with pytest.raises(artifacts.ArtifactError) as error:
        artifacts.describe('x', 'IMAGE', run['outside'] / 'x.png', 'CANDIDATE',
                           resolver=run['resolver'], within=[run['folder']])
    assert error.value.code == 'OUTSIDE_ROOT'


def test_attach_keeps_engine_status_and_blocks_on_failed_selection(run):
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'final_gate': 'PASS'})
    good = select(run, [item(run, 'final.png', 'IMAGE')], 'IMAGE')
    attached = state.attach(result, good)
    state.validate_result(attached)
    assert attached['artifacts'] == good['artifacts'] and attached['review'] == 'CANDIDATE'
    assert result['artifacts'] == []  # the input result is not mutated
    bad = select(run, [item(run, 'a.png', 'IMAGE'), item(run, 'b.png', 'IMAGE')], 'IMAGE')
    stopped = state.attach(result, bad)
    state.validate_result(stopped)
    assert (stopped['execution'], stopped['review'], stopped['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])
    assert stopped['blocked_reason']['code'] == 'AMBIGUOUS_ARTIFACT'
    assert stopped['engine_status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    assert stopped['next_actions'] == ['INSPECT_EVIDENCE']
    failed = state.classify('FAILED', 'NONPIXEL_IMAGE', {'original_error': 'PROVIDER_FAILED'})
    with pytest.raises(ValueError):  # a failed run never carries candidates
        state.attach(failed, good)
    diagnostic = select(run, [item(run, 'bad.png', 'IMAGE', usage='DIAGNOSTIC')], 'IMAGE', usages=('DIAGNOSTIC',))
    kept = state.attach(failed, diagnostic)
    assert kept['execution'] == 'FAILED' and kept['blocked_reason']['code'] == 'PROVIDER_FAILED'
    assert kept['artifacts'][0]['usage'] == 'DIAGNOSTIC'
    approved_item = select(run, [item(run, 'ok.png', 'IMAGE', usage='ADOPTED')], 'IMAGE')
    with pytest.raises(ValueError):  # adopted bytes need an adopted result
        state.attach(result, approved_item)


def test_ledger_decisions_follow_the_exact_bytes(run):
    result = state.classify('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE', {'final_gate': 'PASS'})
    attached = state.attach(result, select(run, [item(run, 'final.png', 'IMAGE')], 'IMAGE'))
    sha = attached['artifacts'][0]['sha256']
    assert state.apply_decisions(attached, {}) == attached
    assert state.apply_decisions(attached, {'0' * 64: 'ADOPTED'}) == attached  # other bytes
    adopted = state.apply_decisions(attached, {sha: 'ADOPTED'})
    assert (adopted['review'], adopted['next_actions'], adopted['game_ready']) == ('ADOPTED', ['USE'], True)
    assert adopted['artifacts'][0]['usage'] == 'ADOPTED'
    rejected = state.apply_decisions(attached, {sha: 'REJECTED'})
    assert (rejected['review'], rejected['next_actions'], rejected['game_ready']) == ('REJECTED', ['FIX_INPUT'], False)
    failed = state.classify('FAILED', 'NONPIXEL_IMAGE', {})
    assert state.apply_decisions(failed, {sha: 'ADOPTED'}) == failed


# ---- summarize_run ------------------------------------------------------------------

def test_summarize_run_delegates_only_to_a_registered_reader(run, monkeypatch):
    manifest = run['folder'] / 'manifest.json'
    manifest.write_text('{"status": "FAILED"}', encoding='utf-8')
    before = snapshot(run['root'])
    with pytest.raises(ValueError):
        results.summarize_run(manifest, kind='manifest.json', resolver=run['resolver'])
    monkeypatch.setattr(results, '_READERS', {})
    unread = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'])
    state.validate_result(unread)
    assert (unread['execution'], unread['next_actions']) == ('UNKNOWN', ['INSPECT_EVIDENCE'])
    assert unread['blocked_reason']['code'] == 'READER_NOT_REGISTERED'

    calls = []

    def reader(path, *, resolver, **verification):
        calls.append((path, verification))
        return state.classify(json.loads(path.read_text(encoding='utf-8'))['status'], 'NONPIXEL_IMAGE', {})

    results.register_reader('STATIC_RUN', reader)
    with pytest.raises(ValueError):
        results.register_reader('STATIC_RUN', reader)
    with pytest.raises(ValueError):
        results.register_reader('OTHER', reader)
    done = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'], allowed_roots=('x',))
    assert done['execution'] == 'FAILED' and calls == [(run['resolver'](manifest), {'allowed_roots': ('x',)})]

    wrong = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'], expected_sha256='1' * 64)
    assert (wrong['execution'], wrong['blocked_reason']['code']) == ('BLOCKED', 'HASH_MISMATCH')
    right = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'],
                                  expected_sha256=digest(manifest))
    assert right['execution'] == 'FAILED'
    outside = run['outside'] / 'manifest.json'
    outside.write_text('{"status": "FAILED"}', encoding='utf-8')
    escaped = results.summarize_run(outside, kind='STATIC_RUN', resolver=run['resolver'])
    assert (escaped['execution'], escaped['blocked_reason']['code']) == ('BLOCKED', 'OUTSIDE_ROOT')
    absent = results.summarize_run(run['folder'] / 'none.json', kind='STATIC_RUN', resolver=run['resolver'])
    assert (absent['execution'], absent['blocked_reason']['code']) == ('UNKNOWN', 'MISSING_RECORD')
    assert len(calls) == 2 and snapshot(run['root']) == before

    results._READERS['STATIC_RUN'] = lambda path, **_: {'status': 'ok'}
    broken = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'])
    assert (broken['execution'], broken['blocked_reason']['code']) == ('UNKNOWN', 'READER_CONTRACT')

    def raising(path, **_):
        raise ValueError(r'C:\secret\path is broken')

    results._READERS['STATIC_RUN'] = raising
    failed = results.summarize_run(manifest, kind='STATIC_RUN', resolver=run['resolver'])
    assert (failed['execution'], failed['blocked_reason']['code']) == ('UNKNOWN', 'UNVERIFIED_RECORD')
    assert 'secret' not in json.dumps(failed)
