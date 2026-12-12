"""E2: execution record, first-error preservation and conservative recovery. No real provider."""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

import assetpipe.manifests as manifests
import assetpipe.pipelines as pipelines
import assetpipe.providers.comfyui as comfy
from assetpipe.brief import make
from assetpipe.manifests import execution
from assetpipe.manifests.execution import ExecutionRecord
from assetpipe.pipelines import create, nonpixel_image
from assetpipe.providers.base import ProviderError
from assetpipe.results import classify, load_cases

ROOT = Path(__file__).resolve().parents[2]
CASES = {row['id']: row for row in load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='E2')['engine']}
GENERATION = {'seed': 5, 'prompt': 'p', 'negative_prompt': '', 'prompt_id': 'prompt-1',
              'generation_parameters': {'width': 64, 'height': 64}}


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ROOT / 'config', tmp_path / 'config')
    return tmp_path


def brief():
    return make(asset_id='test', output_class='NONPIXEL_IMAGE', prompt='fantasy scout')


def sidecar(directory, name, text):
    (directory / '010_generation').mkdir(exist_ok=True)
    (directory / '010_generation' / name).write_text(text, encoding='utf-8')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def expect(case_id, result):
    want = CASES[case_id]['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])


def judged(directory, **kwargs):
    state = execution.assess(directory, **kwargs)
    return state, classify(state['raw_status'], 'NONPIXEL_IMAGE', state['evidence'])


def dead(pid):
    return {'pid': pid, 'created': None}


# ---- create(): input errors, first cause, final write ------------------------------

def test_palette_mismatch_is_rejected_before_any_folder_exists(root):
    value = brief()
    output = root / 'workspace/run'
    source = {'colors': ['#000000'], 'path': 'p', 'sha256': '0' * 64, 'format': 'GPL', 'color_count': 1}
    assert value['constraints']['palette'] != source['colors']
    with pytest.raises(ValueError, match='PALETTE_SOURCE_MISMATCH'):
        create(value, root, output, palette_source=source)
    assert not output.exists() and not (root / 'workspace').exists()


def test_success_records_ordered_events_and_no_fabricated_acceptance(root, monkeypatch):
    calls = []

    def run(brief, workflow, config, directory, manifest, seed):
        calls.append(seed)
        assert execution.active(directory) is not None
        manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'

    monkeypatch.setattr(nonpixel_image, 'run', run)
    output = root / 'workspace/run'
    path = create(brief(), root, output, seed=5)
    record = read(output / 'execution.json')
    assert [row['event'] for row in record['events']] == [
        'LOCAL_STARTED', 'DISPATCH_IMMINENT', 'OUTPUTS_SECURED', 'FINAL_QA', 'FINISHED']
    assert record['events'][-1]['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    assert record['first_error'] is None and record['secondary_errors'] == []
    assert record['process']['pid'] and calls == [5]
    assert execution.active(output) is None
    assert read(path)['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    state, result = judged(output)
    assert state['evidence']['dispatch'] == 'ATTEMPTED' and state['evidence']['prompt_id'] is None
    assert (result['execution'], result['review']) == ('COMPLETED', 'HUMAN_REQUIRED')


def test_route_failure_is_recorded_as_not_sent(root, monkeypatch):
    monkeypatch.setattr(nonpixel_image, 'run', lambda *a, **k: pytest.fail('provider dispatch'))
    value = brief()
    value['workflow_preferences']['id'] = 'no_such_workflow'
    output = root / 'workspace/run'
    with pytest.raises(ValueError):
        create(value, root, output)
    state, result = judged(output)
    assert state['evidence']['dispatch'] == 'NOT_SENT'
    assert (result['execution'], result['dispatch']) == ('FAILED', 'NOT_SENT')


def test_truncated_generation_record_keeps_the_provider_failure(root, monkeypatch):
    def run(brief, workflow, config, directory, manifest, seed):
        sidecar(directory, 'generation.json', '{"seed": 5, "prompt_id": "prom')
        sidecar(directory, 'compiled_prompt.json', '{not json')
        raise ProviderError('PROVIDER_FAILED', 'provider said no')

    monkeypatch.setattr(nonpixel_image, 'run', run)
    output = root / 'workspace/run'
    with pytest.raises(ProviderError, match='provider said no'):
        create(brief(), root, output)
    manifest = read(output / 'run_manifest.json')
    assert manifest['error'] == 'provider said no' and manifest['error_code'] == 'PROVIDER_FAILED'
    assert manifest['status'] == 'FAILED' and manifest['timestamps']['finished']
    record = read(output / 'execution.json')
    assert record['first_error'] == {'code': 'PROVIDER_FAILED', 'type': 'ProviderError'}
    assert [row['code'] for row in record['secondary_errors']] == [
        'COMPILED_PROMPT_UNREADABLE', 'GENERATION_RECORD_UNREADABLE']
    state, result = judged(output)
    assert state['evidence']['prompt_id'] is None  # a truncated record is not acceptance evidence
    expect('bad_sidecar', result)
    assert result['blocked_reason']['code'] == 'PROVIDER_FAILED'


def test_unreadable_sidecar_after_success_is_a_failure_not_a_success(root, monkeypatch):
    def run(brief, workflow, config, directory, manifest, seed):
        sidecar(directory, 'generation.json', json.dumps({'seed': 5}))  # required keys missing
        manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'

    monkeypatch.setattr(nonpixel_image, 'run', run)
    output = root / 'workspace/run'
    with pytest.raises(RuntimeError, match='FINALIZATION_FAILED: GENERATION_RECORD_UNREADABLE'):
        create(brief(), root, output, seed=9)
    manifest = read(output / 'run_manifest.json')
    assert (manifest['status'], manifest['error_code']) == ('FAILED', 'FINALIZATION_FAILED')
    assert manifest['generation']['seed'] == 9  # the partial record was not half applied
    assert judged(output)[1]['execution'] == 'FAILED'


def test_readable_sidecars_are_still_merged(root, monkeypatch):
    def run(brief, workflow, config, directory, manifest, seed):
        sidecar(directory, 'generation.json', json.dumps(GENERATION))
        sidecar(directory, 'compiled_prompt.json', json.dumps({'positive': 'p'}))
        manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'

    monkeypatch.setattr(nonpixel_image, 'run', run)
    output = root / 'workspace/run'
    manifest = read(create(brief(), root, output, seed=9))
    assert manifest['generation']['comfy_prompt_id'] == 'prompt-1'
    assert manifest['generation']['resolution'] == [64, 64]
    assert manifest['generation']['compiled_prompt'] == {'positive': 'p'}
    state, _ = judged(output)
    assert (state['evidence']['dispatch'], state['evidence']['prompt_id']) == ('CONFIRMED', 'prompt-1')


@pytest.mark.parametrize('provider_fails', [False, True])
def test_failed_final_write_never_returns_success(root, monkeypatch, provider_fails):
    def run(brief, workflow, config, directory, manifest, seed):
        if provider_fails:
            raise ProviderError('PROVIDER_FAILED', 'first cause')
        manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'

    monkeypatch.setattr(nonpixel_image, 'run', run)
    real = pipelines.write

    def write(path, value):
        if Path(path).name == 'run_manifest.json' and value['timestamps'].get('finished'):
            raise PermissionError('disk refused the final manifest')
        return real(path, value)

    monkeypatch.setattr(pipelines, 'write', write)
    output = root / 'workspace/run'
    with pytest.raises(ProviderError if provider_fails else PermissionError):
        create(brief(), root, output)
    record = read(output / 'execution.json')
    assert record['events'][-1]['event'] == 'FINISHED' and record['events'][-1]['manifest_written'] is False
    codes = [row['code'] for row in [record['first_error']] + record['secondary_errors']]
    assert codes == (['PROVIDER_FAILED'] if provider_fails else []) + ['MANIFEST_WRITE_FAILED']
    assert read(output / 'run_manifest.json')['status'] == 'RUNNING'  # the stale manifest is not trusted
    state, result = judged(output)
    assert state['evidence']['live'] is False
    assert result['execution'] == ('FAILED' if provider_fails else 'UNKNOWN')
    assert result['review'] == 'NOT_ELIGIBLE'


def test_concurrent_entry_into_one_run_folder_dispatches_at_most_once(root, monkeypatch):
    calls = []
    barrier = Barrier(2)

    def run(brief, workflow, config, directory, manifest, seed):
        calls.append(directory)
        manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'

    monkeypatch.setattr(nonpixel_image, 'run', run)
    output = root / 'workspace/run'

    def attempt(_):
        barrier.wait(timeout=10)
        try:
            return create(brief(), root, output, seed=1)
        except FileExistsError as exc:
            return exc

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(attempt, range(2)))
    assert sum(isinstance(o, FileExistsError) for o in outcomes) == 1
    assert len(calls) == 1
    # Two independent candidate intentions use two folders and are never merged into one.
    other = create(brief(), root, root / 'workspace/run2', seed=1)
    assert len(calls) == 2 and other.parent != output
    assert read(output / 'execution.json')['execution_id'] != read(other.parent / 'execution.json')['execution_id']


# ---- ExecutionRecord ---------------------------------------------------------------

def test_record_is_exclusive_ordered_and_keeps_the_first_error(tmp_path):
    record = ExecutionRecord.start(tmp_path)
    with pytest.raises(FileExistsError):
        ExecutionRecord.start(tmp_path)
    assert execution.active(tmp_path) is record
    record.reference('reservation', 'budget/abc.json')
    record.mark('DISPATCH_IMMINENT')
    for event in ('LOCAL_STARTED', 'DISPATCH_IMMINENT', 'QUEUED'):
        with pytest.raises(ValueError):
            record.mark(event)
    record.mark('OUTPUTS_SECURED')
    with pytest.raises(ValueError):
        record.mark('ACCEPTED', prompt_id='late')  # acceptance is never back-filled
    record.error('FIRST')
    record.error('SECOND', 'OSError')
    record.finish('FAILED')
    with pytest.raises(ValueError):
        record.mark('FINISHED')
    saved = read(tmp_path / 'execution.json')
    assert saved['first_error'] == {'code': 'FIRST', 'type': None}
    assert saved['secondary_errors'] == [{'code': 'SECOND', 'type': 'OSError'}]
    assert saved['references'] == {'reservation': 'budget/abc.json'}
    assert execution.active(tmp_path) is None
    assert not list(tmp_path.glob('*.tmp'))


def test_process_identity_distinguishes_this_process_from_a_reused_pid():
    here = execution.process_identity()
    assert here == execution.process_identity() and here['created']
    assert execution.process_identity(2 ** 22 + 12345)['created'] is None  # no such process


# ---- assess(): interrupted runs ----------------------------------------------------

def interrupted(tmp_path, *events, manifest=None, **facts):
    """Simulate a process that vanished after the given events."""
    record = ExecutionRecord.start(tmp_path)
    for event in events:
        record.mark(event, **facts.get(event, {}))
    execution._active.clear()
    manifests.write(tmp_path / 'run_manifest.json',
                    manifest or {'status': 'RUNNING', 'timestamps': {'started': 'x'}})
    return record


def test_legacy_run_without_record_is_reported_as_unrecorded(tmp_path):
    manifests.write(tmp_path / 'run_manifest.json', {'status': 'RUNNING'})
    assert execution.assess(tmp_path) == {'recorded': False, 'raw_status': None, 'evidence': {}}


def test_lost_receipt_is_unknown_and_reconcile_only(tmp_path):
    record = interrupted(tmp_path, 'DISPATCH_IMMINENT')
    state, result = judged(tmp_path, identity=dead)
    case = CASES['lost_receipt']['evidence']
    assert {k: state['evidence'][k] for k in case} == case
    assert state['raw_status'] == CASES['lost_receipt']['raw_status']
    expect('lost_receipt', result)
    assert state['evidence']['execution_id'] == record.document['execution_id']
    # Before provider code ran, the record says NOT_SENT but the run is still unconfirmed.
    early = tmp_path / 'early'
    early.mkdir()
    interrupted(early)
    state, result = judged(early, identity=dead)
    assert state['evidence']['dispatch'] == 'NOT_SENT' and result['execution'] == 'UNKNOWN'


def test_matching_process_identity_keeps_the_run_running(tmp_path):
    interrupted(tmp_path, 'DISPATCH_IMMINENT')
    state, result = judged(tmp_path)  # this very process started the record
    assert state['evidence']['live'] is True
    expect('verified_running', result)


def test_pid_reuse_old_start_time_and_empty_history_decide_nothing(tmp_path):
    record = interrupted(tmp_path, 'DISPATCH_IMMINENT', 'ACCEPTED', ACCEPTED={'prompt_id': 'prompt-1'})
    pid = record.document['process']['pid']
    asked = []

    def reused(value):
        assert value == pid
        return {'pid': pid, 'created': 'another-process'}

    def history(prompt_id):
        asked.append(prompt_id)
        return 'EMPTY'

    state, result = judged(tmp_path, identity=reused, history=history)
    assert asked == ['prompt-1'] and state['evidence']['remote_history'] == 'EMPTY'
    assert (state['evidence']['dispatch'], state['evidence']['live']) == ('CONFIRMED', False)
    assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])
    assert result['dispatch'] == 'CONFIRMED'
    found = judged(tmp_path, identity=reused, history=lambda _: 'FOUND')
    assert found[1]['execution'] == 'UNKNOWN'  # remote completion is not a local, verified result
    assert judged(tmp_path, identity=reused, history=lambda _: 'whatever')[0]['evidence'][
        'remote_history'] == 'UNREACHABLE'
    # An unknown creation token never proves liveness, even for a PID that exists.
    record.document['process']['created'] = None
    manifests.write(tmp_path / 'execution.json', record.document)
    assert judged(tmp_path, identity=lambda _: {'pid': pid, 'created': None})[0]['evidence']['live'] is False


def test_history_is_only_asked_for_a_confirmed_prompt_id(tmp_path):
    interrupted(tmp_path, 'DISPATCH_IMMINENT')
    state, _ = judged(tmp_path, identity=dead, history=lambda _: pytest.fail('no prompt id to look up'))
    assert 'remote_history' not in state['evidence']
    sidecar(tmp_path, 'generation.json', json.dumps({**GENERATION, 'status': 'RUNNING'}))
    asked = []
    state, result = judged(tmp_path, identity=dead, history=lambda p: asked.append(p) or 'FOUND')
    assert asked == ['prompt-1'] and state['evidence']['dispatch'] == 'CONFIRMED'
    assert result['execution'] == 'UNKNOWN'


def test_collection_interrupted_after_acceptance_stays_unknown(tmp_path):
    interrupted(tmp_path, 'DISPATCH_IMMINENT', 'ACCEPTED', ACCEPTED={'prompt_id': 'prompt-1'})
    (tmp_path / '010_generation').mkdir()
    (tmp_path / '010_generation' / '001_partial.png').write_bytes(b'half')
    state, result = judged(tmp_path, identity=dead)
    assert state['raw_status'] == 'RUNNING' and result['execution'] == 'UNKNOWN'
    assert result['artifacts'] == []


def test_partial_json_is_unknown(tmp_path):
    interrupted(tmp_path, 'DISPATCH_IMMINENT')
    (tmp_path / 'run_manifest.json').write_text('{"status": "CANDIDATE_READY_REVIEW_REQ', encoding='utf-8')
    state, result = judged(tmp_path)
    assert state['raw_status'] is None
    assert (result['execution'], result['review']) == ('UNKNOWN', 'NOT_ELIGIBLE')
    (tmp_path / 'execution.json').write_text('{"events": [', encoding='utf-8')
    state, result = judged(tmp_path)
    assert state == {'recorded': True, 'raw_status': None, 'evidence': {'execution_record': 'UNREADABLE'}}
    assert result['execution'] == 'UNKNOWN'
    (tmp_path / 'execution.json').write_text('{"events": [{"event": "FINISHED"}]}', encoding='utf-8')
    assert execution.assess(tmp_path)['evidence'] == {'execution_record': 'UNREADABLE'}


def test_complete_final_manifest_outranks_a_missing_finish_event(tmp_path):
    final = {'status': 'CANDIDATE_READY_REVIEW_REQUIRED', 'timestamps': {'started': 'x', 'finished': 'y'}}
    interrupted(tmp_path, 'DISPATCH_IMMINENT', 'OUTPUTS_SECURED', 'FINAL_QA', manifest=final)
    state, result = judged(tmp_path, identity=dead)
    assert state['raw_status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    assert (result['execution'], result['review']) == ('COMPLETED', 'HUMAN_REQUIRED')
    # A status that looks final without the finish timestamp is not a final record.
    other = tmp_path / 'other'
    other.mkdir()
    interrupted(other, 'DISPATCH_IMMINENT', manifest={'status': 'CANDIDATE_READY_REVIEW_REQUIRED', 'timestamps': {}})
    assert judged(other, identity=dead)[1]['execution'] == 'UNKNOWN'


def test_assess_writes_nothing(tmp_path):
    interrupted(tmp_path, 'DISPATCH_IMMINENT')
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.iterdir()}
    for _ in range(3):
        execution.assess(tmp_path, identity=dead, history=lambda _: 'EMPTY')
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in tmp_path.iterdir()} == before


# ---- ComfyUI provider --------------------------------------------------------------

class Config:
    def __init__(self, root):
        self.root = root

    def section(self, name):
        return {}


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setattr('assetpipe.prompts.compile_prompt', lambda *a: {'positive': 'p', 'negative': ''})
    monkeypatch.setattr('assetpipe.prompts.workflow_values', lambda *a: {})
    monkeypatch.setattr('assetpipe.providers.comfyui.custom_nodes.require', lambda *a: None)
    return comfy.ComfyUIProvider(Config(tmp_path))


def generate(provider, run):
    value = brief()
    return provider.generate(value, {'workflow_name': 'w', 'id': 'w'}, run / '010_generation', 5)


def test_provider_records_acceptance_only_from_the_runner_record(tmp_path, provider, monkeypatch):
    sent = []

    def run_workflow(config, *, output_dir, **kwargs):
        sent.append(output_dir)
        output_dir.mkdir()
        (output_dir / 'generation.json').write_text(json.dumps(GENERATION), encoding='utf-8')
        raise RuntimeError('connection dropped while collecting')

    monkeypatch.setattr(comfy, 'run_workflow', run_workflow)
    run = tmp_path / 'run'
    run.mkdir()
    record = ExecutionRecord.start(run)
    record.mark('DISPATCH_IMMINENT')
    with pytest.raises(RuntimeError, match='connection dropped'):
        generate(provider, run)
    assert len(sent) == 1  # no automatic resend
    accepted = read(run / 'execution.json')['events'][-1]
    assert (accepted['event'], accepted['prompt_id']) == ('ACCEPTED', 'prompt-1')
    assert read(run / '010_generation/compiled_prompt.json') == {'positive': 'p', 'negative': ''}


def test_provider_leaves_prompt_id_null_when_the_response_was_lost(tmp_path, provider, monkeypatch):
    sent = []

    def run_workflow(config, *, output_dir, **kwargs):
        sent.append(output_dir)
        raise TimeoutError('no answer from /prompt')

    monkeypatch.setattr(comfy, 'run_workflow', run_workflow)
    run = tmp_path / 'run'
    run.mkdir()
    ExecutionRecord.start(run).mark('DISPATCH_IMMINENT')
    with pytest.raises(TimeoutError):
        generate(provider, run)
    execution._active.clear()
    manifests.write(run / 'run_manifest.json', {'status': 'RUNNING', 'timestamps': {}})
    state, result = judged(run, identity=dead)
    assert len(sent) == 1
    assert (state['evidence']['dispatch'], state['evidence']['prompt_id']) == ('ATTEMPTED', None)
    expect('lost_receipt', result)


def test_provider_keeps_the_run_failure_when_the_sidecar_write_also_fails(tmp_path, provider, monkeypatch):
    def run_workflow(config, **kwargs):
        raise RuntimeError('first cause')

    monkeypatch.setattr(comfy, 'run_workflow', run_workflow)

    def refuse(path, value):
        raise PermissionError('sidecar refused')

    monkeypatch.setattr(manifests, 'write', refuse)
    run = tmp_path / 'run'
    run.mkdir()
    with pytest.raises(RuntimeError, match='first cause'):
        generate(provider, run)
    monkeypatch.setattr(comfy, 'run_workflow', lambda config, **kwargs: [run / 'a.png'])
    with pytest.raises(PermissionError):  # on success the failed write is the error
        generate(provider, run)


def test_provider_without_a_record_behaves_as_before(tmp_path, provider, monkeypatch):
    monkeypatch.setattr(comfy, 'run_workflow', lambda config, **kwargs: ['a.png'])
    run = tmp_path / 'run'
    run.mkdir()
    assert generate(provider, run) == ['a.png']
    assert not (run / 'execution.json').exists()


def test_history_lookup_is_get_only(tmp_path, provider, monkeypatch):
    requests = []

    class Client:
        def __init__(self, *args, **kwargs):
            pass

        def _json(self, path, *, method='GET', body=None):
            requests.append((method, path, body))
            if path.endswith('/down'):
                raise OSError('unreachable')
            return {'prompt-1': {'status': {}}} if path.endswith('/prompt-1') else {}

        def __getattr__(self, name):
            pytest.fail(f'history must not call {name}')

    monkeypatch.setattr(comfy, 'ComfyClient', Client)
    assert provider.history('prompt-1') == 'FOUND'
    assert provider.history('gone') == 'EMPTY'
    assert provider.history('down') == 'UNREACHABLE'
    assert requests == [('GET', '/history/prompt-1', None), ('GET', '/history/gone', None),
                        ('GET', '/history/down', None)]
