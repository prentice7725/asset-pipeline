from pathlib import Path
import json
import yaml
from jsonschema import Draft202012Validator
from ..prompts import SCHEMA as PROMPT_SPEC_SCHEMA
from ..art_direction import SCHEMA as ART_DIRECTION_SCHEMA
from ..nonpixel_motion import schema as motion_schema
from ..styles.overrides import DOMAINS, OVERRIDE_FIELDS

OUTPUT_CLASSES = ['PIXEL_STATIC', 'NONPIXEL_IMAGE', 'SFX', 'BGM', 'MODEL_3D', 'NONPIXEL_ANIMATION']
STRINGS = {'type': 'array', 'items': {'type': 'string'}}
def obj(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}

SCHEMA = obj({
    'project_contract_required': {'type': 'boolean'},
    'subject_domain': {'enum': DOMAINS},
    'style_lock': {'type': 'boolean', 'default': True},
    'model_override': {'type': 'string', 'minLength': 1},
    'workflow_override': {'type': 'string', 'minLength': 1},
    'executor_override': {'enum': ['codex', 'grok', 'claude', 'local_python']},
    'override_mode': {'enum': ['USER_MANUAL', 'SUBJECT_RESCUE']},
    'override_reason': {'type': 'string', 'minLength': 1},
    'override_approval': {'type': 'string', 'minLength': 1},
    'failure_evidence': STRINGS,
    'generation_authorization': {'type': 'string', 'minLength': 1},
    'art_direction': ART_DIRECTION_SCHEMA,
    'art_style': {'type': 'string', 'pattern': '^[a-z0-9_]+$'},
    'style_selection_policy': {'enum': ['style_fidelity', 'character_readability']},
    'style_id': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'},
    'project_id': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'},
    'asset_id': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]+$'},
    'asset_type': {'type': 'string', 'minLength': 1},
    'output_class': {'enum': OUTPUT_CLASSES},
    'purpose': {'type': 'string', 'minLength': 1},
    'source': obj({'type': {'enum': ['PROMPT', 'REFERENCE_IMAGE', 'DOCUMENTS']}, 'paths': STRINGS, 'references': STRINGS}, ['type', 'paths', 'references']),
    'identity': obj({'canonical_traits': STRINGS, 'visual_traits': STRINGS}, ['canonical_traits', 'visual_traits']),
    'constraints': obj({'resolution': {'oneOf': [{'type': 'null'}, {'type': 'array', 'items': {'type': 'integer', 'minimum': 1}, 'minItems': 2, 'maxItems': 2}]}, 'transparency': {'type': ['boolean', 'null']}, 'max_file_kb': {'type': ['integer', 'null'], 'minimum': 1}, 'palette': STRINGS, 'silhouette': {'type': ['string', 'null']}, 'style': {'type': ['string', 'null']}}, ['resolution', 'transparency', 'palette', 'silhouette', 'style']),
    # Accepted and ignored: briefs saved before the animation paths were removed still carry it.
    'animation': obj({'action': {'type': ['string', 'null']}, 'frame_target': {'type': ['integer', 'null'], 'minimum': 1}, 'motion_constraints': STRINGS}, ['action', 'frame_target', 'motion_constraints']),
    'workflow_preferences': obj({'id': {'type': ['string', 'null']}, 'model_profile': {'type': 'string', 'minLength': 1}, 'tags': STRINGS, 'preset': {'type': 'string'}, 'allow_experimental': {'type': 'boolean'}}),
    'forbidden_elements': STRINGS, 'unspecified_elements': STRINGS,
    'source_notes': {'type': 'array', 'items': obj({'classification': {'enum': ['EXPLICIT', 'DERIVED', 'UNSPECIFIED']}, 'text': {'type': 'string'}, 'source': {'type': 'string'}}, ['classification', 'text', 'source'])},
    'prompt': {'type': 'string'}, 'negative_prompt': {'type': 'string'}, 'prompt_spec': PROMPT_SPEC_SCHEMA,
    'audio': obj({'duration_seconds': {'type': 'number', 'minimum': 1, 'maximum': 30}}, ['duration_seconds']),
    # SFX 합성 경로: 사람이 만든 rfxgen 파라미터(.rfx)를 해시로 고정한다. 길이는 파라미터가 정한다.
    'synth': obj({'engine': {'const': 'rfxgen'}, 'params_path': {'type': 'string', 'minLength': 1},
                  'params_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                  'library_id': {'type': 'string', 'pattern': '^[a-z0-9][a-z0-9_]{0,63}$'}}, ['engine', 'params_path', 'params_sha256']),
    'bgm': obj({'duration_seconds': {'type': 'number', 'minimum': 10, 'maximum': 300}, 'instrumental': {'type': 'boolean'},
                'lyrics': {'type': 'string'}, 'tempo_bpm': {'type': 'integer', 'minimum': 40, 'maximum': 240},
                'mood': {'type': 'string', 'minLength': 1}, 'loop': {'type': 'boolean'}}, ['duration_seconds']),
    # MODEL_3D: source.paths holds the front image; reference_views names source.references in order.
    # left is the view from the character's own left side.
    'model_3d': obj({'reference_views': {'type': 'array', 'items': {'enum': ['left', 'back', 'right']}, 'uniqueItems': True},
                     'target_triangles': {'type': 'integer', 'minimum': 500, 'maximum': 100000},
                     'texture_size': {'enum': [256, 512, 1024, 2048]},
                     'max_silhouette_difference_percent': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 10},
                     'view_projection': {'type': 'boolean'},
                     'texture_focus': obj({'box': {'type': 'array', 'items': {'type': 'number', 'minimum': 0, 'maximum': 1}, 'minItems': 4, 'maxItems': 4},
                                           'density': {'type': 'number', 'minimum': 1, 'maximum': 4}}, ['box'])}),
    # NONPIXEL_ANIMATION: source.paths holds the character image; motion says what it does and the cell it fills.
    'motion': motion_schema(),
}, ['asset_id', 'asset_type', 'output_class', 'purpose', 'source', 'identity', 'constraints', 'workflow_preferences', 'forbidden_elements', 'unspecified_elements', 'source_notes'])
SCHEMA['$schema'] = 'https://json-schema.org/draft/2020-12/schema'

def validate(brief):
    errors = sorted(Draft202012Validator(SCHEMA).iter_errors(brief), key=lambda e: str(e.path))
    if errors:
        raise ValueError('; '.join(f'{".".join(map(str, e.path)) or "brief"}: {e.message}' for e in errors))
    if 'synth' in brief and (brief['output_class'] != 'SFX' or 'audio' in brief):
        raise ValueError('SFX_SYNTH_INVALID: synth parameters are SFX-only and define their own duration')
    if brief.get('project_contract_required') and (not brief.get('project_id') or brief['output_class'] != 'NONPIXEL_IMAGE'):
        raise ValueError('Required project contract needs project_id and NONPIXEL_IMAGE')
    if OVERRIDE_FIELDS & brief.keys():
        if brief['output_class'] != 'NONPIXEL_IMAGE' or not brief.get('art_style'):
            raise ValueError('Override requires NONPIXEL_IMAGE and an explicit art_style')
        if (brief.get('model_override') or brief.get('workflow_override') or brief.get('executor_override')) and not brief.get('override_mode'):
            raise ValueError('Explicit override requires override_mode and user approval')
    if 'bgm' in brief and brief['output_class'] != 'BGM':
        raise ValueError('bgm settings are only supported for BGM')
    if 'model_3d' in brief and brief['output_class'] != 'MODEL_3D':
        raise ValueError('model_3d settings are only supported for MODEL_3D')
    if brief['output_class'] == 'MODEL_3D':
        from ..model3d import validate_brief
        validate_brief(brief)
    if 'motion' in brief and brief['output_class'] != 'NONPIXEL_ANIMATION':
        raise ValueError('motion settings are only supported for NONPIXEL_ANIMATION')
    if brief['output_class'] == 'NONPIXEL_ANIMATION':
        from ..nonpixel_motion import validate_brief
        validate_brief(brief)
    if brief['output_class'] == 'BGM':
        if 'audio' in brief:
            raise ValueError('BGM uses bgm settings, not the SFX audio contract')
        music = brief.get('bgm', {})
        # Instrumental is the default; vocals require explicit lyrics and remain a listening review item.
        if music.get('instrumental', True) and music.get('lyrics', '').strip():
            raise ValueError('Instrumental BGM requires empty lyrics; set instrumental false for vocals')
        if not music.get('instrumental', True) and not music.get('lyrics', '').strip():
            raise ValueError('Vocal BGM requires explicit lyrics')
    if 'art_direction' in brief and brief['output_class'] != 'NONPIXEL_IMAGE':
        raise ValueError('Art direction supports NONPIXEL_IMAGE only')
    if brief.get('prompt_spec', {}).get('subject_integrity') or brief.get('prompt_spec', {}).get('art_direction'):
        from ..prompts import from_brief
        if 'art_direction' in brief:
            raise ValueError('Use structured PromptSpec direction or legacy brief focal intent separately')
        from_brief(brief)
    project = brief.get('project_id', 'default')
    if project.upper() in {'CON', 'PRN', 'AUX', 'NUL', *[f'COM{i}' for i in range(10)], *[f'LPT{i}' for i in range(10)]}:
        raise ValueError('project_id cannot be a reserved Windows directory name')
    if brief['source']['type'] != 'PROMPT' and not brief['source']['paths']:
        raise ValueError('Reference/document sources require paths')
    if brief['source']['type'] == 'PROMPT' and not brief.get('prompt', '').strip() and not brief.get('prompt_spec', {}).get('subject', '').strip():
        raise ValueError('Prompt source requires a nonempty prompt')
    return brief

def load(path):
    path = Path(path).resolve()
    brief = validate(yaml.safe_load(path.read_text(encoding='utf-8')))
    for key in ['paths', 'references']:
        brief['source'][key] = [str((path.parent / p).resolve()) for p in brief['source'][key]]
    if brief['source']['type'] == 'DOCUMENTS':
        for note in brief['source_notes']:
            note['source'] = str((path.parent / note['source']).resolve())
    if brief.get('motion', {}).get('source_video'):
        brief['motion']['source_video'] = str((path.parent / brief['motion']['source_video']).resolve())
    return brief

def make(*, asset_id, output_class, prompt='', reference=None, motion=None):
    return validate({**({'motion': motion} if motion else {}), 'asset_id': asset_id, 'asset_type': 'character', 'output_class': output_class,
        'purpose': 'game asset candidate', 'source': {'type': 'REFERENCE_IMAGE' if reference else 'PROMPT', 'paths': [str(Path(reference).resolve())] if reference else [], 'references': []},
        'identity': {'canonical_traits': [], 'visual_traits': []},
        'constraints': {'resolution': None, 'transparency': None, 'palette': [], 'silhouette': None, 'style': None},
        'workflow_preferences': {}, 'forbidden_elements': [], 'unspecified_elements': ['identity', 'resolution', 'palette', 'silhouette', 'style'],
        'source_notes': [{'classification': 'EXPLICIT', 'text': prompt or 'Provided reference image', 'source': 'user input'}], 'prompt': prompt})
