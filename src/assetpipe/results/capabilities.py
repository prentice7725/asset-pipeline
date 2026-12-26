"""capabilities_v1: what each interface really supports, per output class and workflow.

A description only. No row grants permission to run anything: routing and authorization are
still decided per request. Whatever was not checked is UNKNOWN; a reachable ComfyUI does not make
a particular graph READY. Every output ends as a candidate that a person adopts or rejects.
"""
import json
from pathlib import Path

from ..nonpixel_motion import ACTIONS as MOTIONS
from .state import AUDIO_REVIEW, VISUAL_REVIEW

VERSION = 1
ENVIRONMENTS = ('READY', 'BLOCKED', 'UNKNOWN')
EVIDENCE = ('CONTRACT_ONLY', 'OFFLINE_TESTED', 'REAL_RUNS', 'REAL_VERIFIED', 'UNKNOWN')
INTERFACES = ('MCP', 'CLI_ONLY')
ROW_KEYS = ('output_class', 'workflow_id', 'interface', 'operation', 'registry_status', 'selection',
            'environment', 'evidence', 'requirements', 'actions', 'review_required')
# Recorded validation states, matched exactly. Anything else is UNKNOWN, including older notes
# this table cannot re-check.
_EVIDENCE = {'REAL_GENERATION_VERIFIED': 'REAL_VERIFIED', 'REAL_GENERATION_AND_AUDIO_QA_PASS': 'REAL_VERIFIED',
             'REAL_GENERATION_RUN_FULL_PASS_PENDING': 'OFFLINE_TESTED',
             'OFFLINE_CONTRACT_PASS_GENERATION_NOT_RUN': 'CONTRACT_ONLY', 'NOT_VERIFIED': 'CONTRACT_ONLY',
             'CONFIGURED_OFFICIAL_BASELINE_NOT_GENERATION_VERIFIED': 'CONTRACT_ONLY',
             'CONFIGURED_OFFICIAL_TURBO_NOT_GENERATION_VERIFIED': 'CONTRACT_ONLY'}
OUTPUT_CLASSES = ('NONPIXEL_IMAGE', 'PIXEL_STATIC', 'PIXEL_ANIMATION', 'SFX', 'BGM', 'MODEL_3D', 'NONPIXEL_ANIMATION')
_COMPLETED = set(VISUAL_REVIEW + AUDIO_REVIEW)


def completed_runs(roots):
    """Count finished runs per workflow id from the run_manifest.json files under ``roots``."""
    counts = {}
    for root in roots:
        for path in Path(root).rglob('run_manifest.json'):
            try:
                manifest = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            workflow = manifest.get('workflow') if isinstance(manifest, dict) else None
            workflow_id = workflow.get('id') if isinstance(workflow, dict) else workflow
            if isinstance(workflow_id, str) and manifest.get('status') in _COMPLETED:
                counts[workflow_id] = counts.get(workflow_id, 0) + 1
    return counts


def _ready(flag):
    return 'READY' if flag is True else 'BLOCKED' if flag is False else 'UNKNOWN'


def _row(output_class, workflow_id, interface, operation, *, registry_status=None, selection=None,
         environment='UNKNOWN', evidence='UNKNOWN', requirements=(), actions=(), review_required=None):
    return {'output_class': output_class, 'workflow_id': workflow_id, 'interface': interface, 'operation': operation,
            'registry_status': registry_status, 'selection': selection, 'environment': environment,
            'evidence': evidence, 'requirements': list(requirements), 'actions': list(actions),
            'review_required': list(['ADOPTION'] if review_required is None else review_required)}


def _evidence(entry, completed=0):
    status = (entry.get('validation') or {}).get('status')
    found = _EVIDENCE.get(status, 'UNKNOWN')
    check = entry.get('evidence_check')
    if check is not None and check.get('status') != 'PASS':
        return 'UNKNOWN'  # the recorded evidence no longer matches the current graph
    if found != 'REAL_VERIFIED' and completed:
        return 'REAL_RUNS'  # finished runs are on record even though no validation record says so
    return found


def _environment(entry, comfy, providers):
    engine = entry.get('engine', 'comfyui')
    if engine == 'comfyui':
        # Reachability alone says nothing about this graph's nodes and models.
        return 'BLOCKED' if comfy is False else 'UNKNOWN'
    state = (providers.get(engine) or {}).get('status')
    return 'UNKNOWN' if state is None else 'READY' if state == 'AVAILABLE' else 'BLOCKED'


def matrix(registry, *, environment=None, providers=None, runs=None):
    """Build capabilities_v1 from the effective registry and the diagnostics already gathered.

    ``environment`` is api.capabilities' environment_readiness ({'comfyui': {'ready': bool}, ...});
    ``providers`` is diagnose_providers' result. ``runs`` is completed_runs' result. Missing diagnostics
    leave rows UNKNOWN.
    """
    environment, providers, runs = environment or {}, providers or {}, runs or {}
    tools = {name: (environment.get(name) or {}).get('ready') for name in ('comfyui', 'aseprite', 'ffmpeg', 'blender')}
    rows = []
    for workflow_id, entry in registry.items():
        output_class, status = entry['output_class'], entry['status']
        requirements = []
        if entry.get('selection') == 'explicit_only' or status != 'ACTIVE':
            requirements.append('EXPLICIT_WORKFLOW_ID')
        if status == 'EXPERIMENTAL':
            requirements.append('ALLOW_EXPERIMENTAL')
        shared = {'registry_status': status, 'selection': entry.get('selection'),
                  'evidence': _evidence(entry, runs.get(workflow_id, 0)),
                  'environment': _environment(entry, tools['comfyui'], providers)}
        if entry.get('billing') == 'PAID_PER_CALL':
            requirements.append('PAID_PER_CALL')
        if output_class == 'MODEL_3D':
            requirements += ['FRONT_IMAGE', 'BLENDER']
            if tools['blender'] is False:
                shared['environment'] = 'BLOCKED'
        if output_class == 'NONPIXEL_ANIMATION':
            requirements += ['CHARACTER_IMAGE', 'FFMPEG']
            shared['actions'] = list(MOTIONS)
            if tools['ffmpeg'] is False:
                shared['environment'] = 'BLOCKED'
        if entry.get('engine') == 'rfxgen':
            requirements.append('EXPLICIT_RFX_FILE')
        rows.append(_row(output_class, workflow_id, 'MCP', 'GENERATE', **shared, requirements=requirements))
    # Paths the MCP tools do not run. Listed so that a host does not try an MCP call for them.
    rows += [
        _row('PIXEL_ANIMATION', None, 'CLI_ONLY', 'PIXEL64_ANIMATION', evidence='OFFLINE_TESTED',
             environment=_ready(None if None in (tools['aseprite'], tools['ffmpeg']) else tools['aseprite'] and tools['ffmpeg']),
             actions=['walk', 'idle', 'attack'],
             requirements=['ADOPTED_64PX_MASTER', 'ONE_MOTION_VIDEO', 'HUMAN_FRAME_SELECTION']),
        _row('PIXEL_STATIC', None, 'CLI_ONLY', 'AGENT_EDIT', evidence='OFFLINE_TESTED', environment=_ready(tools['aseprite']),
             requirements=['SESSION_COPY']),
        _row('NONPIXEL_IMAGE', None, 'CLI_ONLY', 'REFERENCE_EDIT', evidence='OFFLINE_TESTED',
             requirements=['EXPLICIT_WORKFLOW_ID', 'ONE_PARENT_IMAGE', 'AUTHORIZATION']),
    ]
    # Adoption is a person's decision, recorded with `assetpipe adopt|reject FILE`.
    rows += [_row(output_class, None, 'CLI_ONLY', 'ADOPT', evidence='OFFLINE_TESTED', environment='READY',
                  requirements=['HUMAN_DECISION'], review_required=[]) for output_class in OUTPUT_CLASSES]
    return {'version': VERSION, 'grants_execution': False, 'rows': rows}


def validate_matrix(value):
    """Raise ValueError unless ``value`` is a well-formed capabilities_v1."""
    if not isinstance(value, dict) or value.get('version') != VERSION or value.get('grants_execution') is not False:
        raise ValueError('Malformed capabilities_v1')
    keys = set()
    for row in value.get('rows') or [None]:
        if (not isinstance(row, dict) or tuple(row) != ROW_KEYS or row['environment'] not in ENVIRONMENTS
                or row['evidence'] not in EVIDENCE or row['interface'] not in INTERFACES
                or any(not isinstance(row[k], list) or any(not isinstance(v, str) for v in row[k])
                       for k in ('requirements', 'actions', 'review_required'))):
            raise ValueError('Malformed capabilities_v1 row')
        key = tuple(row[k] for k in ROW_KEYS[:4])
        if key in keys:
            raise ValueError('Duplicate capabilities_v1 row')
        keys.add(key)
    return value
