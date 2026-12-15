"""asset_build_brief output goes to asset_route unchanged; the documented project shape is what routes.

Field report: a request_text-only brief for isekai_examiner was edited by hand before routing and still
failed. These tests pin what PROJECT_PORTRAIT_HANDOFF.md tells callers to send. No network, no generation.
"""
import copy
from pathlib import Path

import pytest
import yaml

from assetpipe.brief import make
from integrations.mcp.tools.adapter import Adapter

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def adapter(tmp_path, monkeypatch):
    import assetpipe.portrait_delivery as delivery
    monkeypatch.setattr(delivery, 'preflight', lambda value: None)  # the local U2NetP file is not in CI
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')],
                                      'output_root': str(tmp_path / 'outputs')}))
    return Adapter(config)


def portrait():
    b = make(asset_id='portrait_contract', output_class='NONPIXEL_IMAGE', prompt='Source-defined applicant')
    b.update(asset_type='character_portrait', project_id='isekai_examiner', project_contract_required=True)
    b['workflow_preferences'] = {'id': 'krea2_base', 'model_profile': 'krea2'}
    b['constraints'].update(resolution=[1212, 1300], transparency=True)
    b['prompt_spec'] = {'subject': 'Source-defined applicant', 'subject_integrity': {
        'class': 'character_portrait', 'identity_source': 'test source', 'whole_subject_required': False,
        'physically_connected_body': True, 'mandatory_parts': ['head', 'neck', 'shoulders', 'upper torso']}}
    return b


def test_prepared_project_brief_routes_without_edits(adapter):
    prepared = portrait()
    built = adapter.build_brief(request_text='portrait', output_class='NONPIXEL_IMAGE', prepared_brief=copy.deepcopy(prepared))
    assert built['status'] == 'BRIEF_READY'
    routed = adapter.route(built['brief'])
    assert routed['status'] == 'ROUTED' and routed['selected_workflow'] == 'krea2_base'
    assert routed['delivery_handling']['operation'] == 'LOCAL_MASK_UNIFORM_CONTAIN'
    assert routed['style_selection']['selection_source'] == 'PROJECT_VISUAL_SOT'


def test_request_text_brief_is_schema_valid_but_not_a_project_class(adapter):
    """request_text alone always gives asset_type 'character'; the project registers no such class."""
    built = adapter.build_brief(request_text='background illustration, no people', output_class='NONPIXEL_IMAGE',
                                project_id='isekai_examiner')
    assert built['brief']['asset_type'] == 'character'
    routed = adapter.route(built['brief'])
    assert routed['status'] == 'BLOCKED' and routed['reason'] == 'PROJECT_ASSET_CONTRACT_UNREGISTERED: character'


def test_project_alpha_needs_the_explicit_contract_opt_in(adapter):
    b = portrait()
    del b['project_contract_required']
    routed = adapter.route(b)
    assert routed['status'] == 'BLOCKED' and 'transparent_output' in routed['missing_capabilities']


def test_subject_integrity_belongs_under_prompt_spec(adapter):
    b = portrait()
    b['subject_integrity'] = b['prompt_spec'].pop('subject_integrity')
    with pytest.raises(ValueError, match="'subject_integrity' was unexpected"):
        adapter.route(b)


def test_unregistered_project_id_gets_no_project_style(adapter):
    """A misspelled project id without the opt-in silently takes the common path; with it, it blocks."""
    b = portrait()
    b.update(project_id='isekai-immigration', asset_type='character')
    del b['project_contract_required'], b['prompt_spec']['subject_integrity']
    routed = adapter.route(b)
    assert routed['status'] == 'ROUTED' and 'style_selection' not in routed
    b['project_contract_required'] = True
    blocked = adapter.route(b)
    assert blocked['status'] == 'BLOCKED' and blocked['reason'] == 'PROJECT_SOT_UNREGISTERED: isekai-immigration'
