"""H2: capabilities_v1 says what each interface supports and never grants execution. No network, no generation."""
import copy
import json
from pathlib import Path

import pytest

from assetpipe import api
from assetpipe.brief import make
from assetpipe.registry import load_registry
from assetpipe.results import load_cases
from assetpipe.results.capabilities import matrix, validate_matrix

ROOT = Path(__file__).resolve().parents[3]
CASE = load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='H2')['hosts'][0]
LEGACY_KEYS = ('supported_output_classes', 'input_types', 'active_workflows', 'validated_workflows', 'providers',
               'provider_readiness', 'external_cli_workflows', 'animation_actions', 'optional_recovery',
               'nonpixel_motion', 'environment_readiness', 'limitations')


@pytest.fixture(autouse=True)
def evidence_held(monkeypatch):
    """The recorded krea2_pixel64 hashes come from a CRLF checkout and do not match an LF one.
    These tests are about the table, so the registry's evidence check is held at "no problem";
    the demotion test sets the demoted state itself."""
    monkeypatch.setattr('assetpipe.registry.workflow_evidence_problem', lambda key, item, root: None)


@pytest.fixture
def offline(monkeypatch):
    class Offline:
        def __init__(self, *a, **k): pass

        def check_connection(self): raise OSError('offline')
    monkeypatch.setattr(api, 'ComfyClient', Offline)
    monkeypatch.setattr('assetpipe.providers.diagnose_providers', lambda config, engines=None: {
        'codex_cli': {'status': 'AVAILABLE'}, 'grok_cli': {'status': 'UNAUTHENTICATED'}})
    return api.capabilities(ROOT)


def rows(table, **match):
    return [row for row in table['rows'] if all(row[k] == v for k, v in match.items())]


def one(table, **match):
    found = rows(table, **match)
    assert len(found) == 1, match
    return found[0]


def test_existing_fields_stay_and_the_table_is_small_and_plain(offline):
    assert all(key in offline for key in LEGACY_KEYS)
    assert offline['animation_actions'] == {'PIXEL_ANIMATION': ['walk'], 'NONPIXEL_ANIMATION': []}
    table = validate_matrix(offline['capabilities_v1'])
    assert table['grants_execution'] is False
    text = json.dumps(table)
    before = len(json.dumps({k: v for k, v in offline.items() if k != 'capabilities_v1'}, default=str))
    assert len(text) < 12000 and len(text) < before * 2  # recorded: the table stays a summary
    assert not any(word in text.lower() for word in ('prompt', 'base64', 'token', 'api_key', 'c:\\\\', '/users/'))
    assert {row['workflow_id'] for row in rows(table, interface='MCP')} == set(load_registry(ROOT)) - {'nonpixel_motion_contract'}


def test_registry_status_and_real_evidence_are_reported_separately(offline):
    table = offline['capabilities_v1']
    pixel64 = one(table, workflow_id='krea2_pixel64')
    assert (pixel64['registry_status'], pixel64['evidence'], pixel64['selection']) == ('VALIDATED', 'REAL_VERIFIED', 'explicit_only')
    assert pixel64['requirements'] == ['EXPLICIT_WORKFLOW_ID'] and 'STATIC_APPROVAL' in pixel64['review_required']
    active = one(table, workflow_id='anima_base')
    assert (active['registry_status'], active['evidence']) == ('ACTIVE', 'UNKNOWN')  # ACTIVE is not proof by itself
    assert one(table, workflow_id='audio_stable_audio_3_medium')['evidence'] == 'REAL_VERIFIED'
    for workflow in ('audio_yue2_bgm', 'sfx_rfxgen'):
        row = one(table, workflow_id=workflow)
        assert (row['registry_status'], row['evidence']) == ('EXPERIMENTAL', 'CONTRACT_ONLY')
        assert 'ALLOW_EXPERIMENTAL' in row['requirements'] and row['review_required'] == ['LISTENING_REVIEW']
    assert 'EXPLICIT_RFX_FILE' in one(table, workflow_id='sfx_rfxgen')['requirements']


def test_environment_is_unknown_unless_it_was_actually_checked(offline, monkeypatch):
    table = offline['capabilities_v1']
    assert one(table, workflow_id='krea2_pixel64')['environment'] == 'BLOCKED'  # ComfyUI unreachable
    assert one(table, workflow_id='codex_imagegen')['environment'] == 'READY'
    assert one(table, workflow_id='grok_imagine')['environment'] == 'BLOCKED'
    assert one(table, workflow_id='sfx_rfxgen')['environment'] == 'UNKNOWN'  # no diagnostic for this tool
    registry = load_registry(ROOT)
    reachable = matrix(registry, environment={'comfyui': {'ready': True}}, providers={})
    assert {row['environment'] for row in rows(reachable, interface='MCP') if registry[row['workflow_id']].get('engine', 'comfyui') == 'comfyui'} == {'UNKNOWN'}
    nothing = matrix(registry)
    assert {row['environment'] for row in nothing['rows']} == {'UNKNOWN'}
    validate_matrix(nothing)


def test_cli_only_paths_are_not_offered_as_mcp_calls(offline):
    table = offline['capabilities_v1']
    legacy = one(table, output_class='PIXEL_ANIMATION', interface='MCP')
    assert (legacy['operation'], legacy['actions']) == ('CONTINUE_ANIMATION', ['walk'])
    assert 'LEGACY_BLUE_TUNIC_PROFILE' in legacy['requirements']
    pixel64 = one(table, operation='PIXEL64_ANIMATION')
    assert (pixel64['interface'], pixel64['actions'], pixel64['workflow_id']) == ('CLI_ONLY', ['walk', 'idle', 'attack'], None)
    motion = one(table, output_class='NONPIXEL_ANIMATION')
    assert (motion['interface'], motion['operation']) == ('CLI_ONLY', 'MOTION_JOB') and 'PINNED_MOTION_JOB' in motion['requirements']
    assert not rows(table, output_class='NONPIXEL_ANIMATION', interface='MCP')
    for operation in ('STATIC_APPROVAL', 'AGENT_EDIT', 'REFERENCE_EDIT', 'LISTENING_REVIEW'):
        assert {row['interface'] for row in rows(table, operation=operation)} == {'CLI_ONLY'}


def test_demoted_workflow_needs_new_consent_and_is_not_real_verified(monkeypatch):
    assert CASE['id'] == 'evidence_demotion' and CASE['expect']['outcome'] == 'BLOCKED'
    registry = copy.deepcopy(load_registry(ROOT))
    assert registry['krea2_pixel64']['status'] == 'VALIDATED'
    registry['krea2_pixel64'].update(status='EXPERIMENTAL',
                                     evidence_check={'status': 'DEMOTED_TO_EXPERIMENTAL', 'reason': 'graph changed'})
    monkeypatch.setattr(api, 'load_registry', lambda root: registry)
    row = [r for r in matrix(registry)['rows'] if r['workflow_id'] == 'krea2_pixel64'][0]
    assert (row['registry_status'], row['evidence']) == ('EXPERIMENTAL', 'UNKNOWN') and 'ALLOW_EXPERIMENTAL' in row['requirements']
    brief = api.build_brief(request_text='gold coin', output_class='PIXEL_STATIC', asset_id='coin64', workflow_id='krea2_pixel64')
    assert brief['workflow_preferences'].get('allow_experimental') is not True  # choosing a workflow is not consent
    decision = api.route_brief(brief, ROOT)
    assert (decision['status'], decision['selected_workflow']) == (CASE['expect']['outcome'], None)


@pytest.mark.parametrize('change', [{'grants_execution': True}, {'version': 2}, {'rows': []}])
def test_malformed_tables_are_rejected(change):
    table = {**matrix(load_registry(ROOT)), **change}
    with pytest.raises(ValueError):
        validate_matrix(table)
    table = matrix(load_registry(ROOT))
    table['rows'].append(dict(table['rows'][0]))
    with pytest.raises(ValueError):
        validate_matrix(table)
    table['rows'][-1] = {**table['rows'][0], 'workflow_id': 'x', 'environment': 'OK'}
    with pytest.raises(ValueError):
        validate_matrix(table)


@pytest.mark.parametrize('answers', [[OSError('timed out'), {'system': {}}], [{'system': {'comfyui_version': 'X'}}, OSError('timed out')]])
def test_comfyui_is_probed_once_and_both_fields_agree(monkeypatch, answers):
    """A busy ComfyUI could answer one probe and time out on the next; one response must not say both."""
    calls = []

    class Flaky:
        def __init__(self, *a, **k): pass

        def check_connection(self):
            answer = answers[len(calls)]
            calls.append(answer)
            if isinstance(answer, Exception):
                raise answer
            return answer
    monkeypatch.setattr(api, 'ComfyClient', Flaky)
    monkeypatch.setattr('assetpipe.providers.comfyui.ComfyClient', Flaky)
    monkeypatch.setattr('assetpipe.providers.diagnose_providers', lambda config, engines=None: {
        'codex_cli': {'status': 'AVAILABLE'}, 'grok_cli': {'status': 'UNAUTHENTICATED'}})
    result = api.capabilities(ROOT)
    ready = result['environment_readiness']['comfyui']['ready']
    assert len(calls) == 1
    assert result['provider_readiness']['comfyui']['status'] == ('AVAILABLE' if ready else 'UNAVAILABLE')
