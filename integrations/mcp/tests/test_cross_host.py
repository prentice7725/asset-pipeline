"""H5 (server side only): the changed server answering a client that knows nothing about result_v1.

The old client is emulated from its documented behavior (docs/factory/asset-engine/hosts.md F3-F5):
it reads the legacy fields, stops on FAILED, and otherwise takes the first image in ``outputs``.
New-client combinations belong to hf-game-studio (H4) and are NOT_RUN here.
"""
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe.results import load_cases
from integrations.mcp.tests.test_run_recovery import RUN, host  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[3]
LEGACY_KEYS = ('run_id', 'project_id', 'status', 'manifest', 'outputs', 'qa', 'review_items')


def old_client_pick(response):
    """What a result_v1-unaware consumer would copy into a game: the first image it is shown."""
    assert all(key in response for key in LEGACY_KEYS)
    if response['status'] in ('FAILED', 'STARTING', 'RUNNING', 'BLOCKED', 'UNAVAILABLE'):
        return None
    return next((path for path in response['outputs'] if path.lower().endswith('.png')), None)


def candidate(host, status='CANDIDATE_READY_REVIEW_REQUIRED', output_class='NONPIXEL_IMAGE', **extra):
    run = host.plant(output_class=output_class)
    image = host.image(run)
    host.plant('STARTING', host.manifest(status, [image], output_class=output_class, **extra), output_class=output_class)
    return image


@pytest.mark.parametrize('status,output_class', [('CANDIDATE_READY_REVIEW_REQUIRED', 'NONPIXEL_IMAGE'),
                                                 ('PIXEL_GATE_REVIEW_REQUIRED', 'PIXEL_STATIC'),
                                                 ('RESOLUTION_REVIEW_REQUIRED', 'PIXEL_STATIC')])
def test_old_client_still_gets_a_verified_candidate(host, status, output_class):
    image = candidate(host, status, output_class)
    response = host.inspect()
    assert old_client_pick(response) == str(image) and response['status'] == 'REVIEW_REQUIRED'
    assert response['game_ready'] is False


@pytest.mark.parametrize('scenario', ['failed', 'tampered', 'other_project', 'lost', 'running'])
def test_old_client_is_shown_nothing_it_could_wrongly_adopt(host, scenario):
    if scenario == 'failed':
        candidate(host, 'FAILED')
    elif scenario == 'tampered':
        Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(candidate(host))
    elif scenario == 'other_project':
        candidate(host, project_id='other-game')
    elif scenario == 'lost':
        host.plant('STARTING')
    else:
        candidate(host, 'RUNNING')
    response = host.inspect()
    assert old_client_pick(response) is None and response['outputs'] == []
    if scenario in ('lost', 'running'):
        # An old client stops on FAILED; a new one reads RECONCILE_ONLY. Neither may submit again.
        assert (response['status'], response['error_code']) == ('FAILED', 'RUN_STATE_UNKNOWN')
        assert response['result_v1']['next_actions'] == ['RECONCILE_ONLY']
    assert host.calls == []  # zero generation calls in every combination


def test_host_cases_this_repository_cannot_run_are_listed_not_passed():
    hosts = load_cases(ROOT / 'docs/factory/asset-engine/cases.json')['hosts']
    here = {row['id'] for row in hosts if row['owner'] in ('H1', 'H2', 'H3')}
    assert here == {'lost_child', 'evidence_demotion', 'tool_error'}
    # H4 cases and the H5 legacy-response case need the hf-game-studio client: NOT_RUN in this repository.
    assert {row['id'] for row in hosts} - here == {
        'missing_resolution', 'lost_generate_response', 'resume_existing', 'blocked_second', 'failed_pick',
        'tampered_from', 'valid_pick', 'old_response'}
