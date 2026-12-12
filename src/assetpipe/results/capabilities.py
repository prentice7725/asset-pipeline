"""capabilities_v1: what each interface really supports, per output class and workflow.

A description only. No row grants permission to run anything: routing, authorization, budgets
and reviews are still decided by the existing gates for each request. Whatever was not checked
is UNKNOWN; a reachable ComfyUI does not make a particular graph READY.
"""

VERSION = 1
ENVIRONMENTS = ('READY', 'BLOCKED', 'UNKNOWN')
EVIDENCE = ('CONTRACT_ONLY', 'OFFLINE_TESTED', 'REAL_VERIFIED', 'UNKNOWN')
INTERFACES = ('MCP', 'CLI_ONLY')
ROW_KEYS = ('output_class', 'workflow_id', 'interface', 'operation', 'registry_status', 'selection',
            'environment', 'evidence', 'requirements', 'actions', 'review_required')
# Recorded validation states, matched exactly. Anything else is UNKNOWN, including older notes
# this table cannot re-check.
_EVIDENCE = {'REAL_GENERATION_VERIFIED': 'REAL_VERIFIED', 'REAL_GENERATION_AND_AUDIO_QA_PASS': 'REAL_VERIFIED',
             'OFFLINE_CONTRACT_PASS_GENERATION_NOT_RUN': 'CONTRACT_ONLY', 'NOT_VERIFIED': 'CONTRACT_ONLY',
             'CONFIGURED_OFFICIAL_BASELINE_NOT_GENERATION_VERIFIED': 'CONTRACT_ONLY',
             'CONFIGURED_OFFICIAL_TURBO_NOT_GENERATION_VERIFIED': 'CONTRACT_ONLY'}
_REVIEW = {'PIXEL_STATIC': ['RESOLUTION_REVIEW', 'ASEPRITE_REVIEW', 'STATIC_APPROVAL'],
           'PIXEL_ANIMATION': ['ASEPRITE_REVIEW', 'ANIMATION_APPROVAL'], 'NONPIXEL_IMAGE': ['HUMAN_REVIEW'],
           'NONPIXEL_ANIMATION': ['HUMAN_REVIEW'], 'SFX': ['LISTENING_REVIEW'], 'BGM': ['LISTENING_REVIEW']}


def _ready(flag):
    return 'READY' if flag is True else 'BLOCKED' if flag is False else 'UNKNOWN'


def _row(output_class, workflow_id, interface, operation, *, registry_status=None, selection=None,
         environment='UNKNOWN', evidence='UNKNOWN', requirements=(), actions=(), review_required=None):
    return {'output_class': output_class, 'workflow_id': workflow_id, 'interface': interface, 'operation': operation,
            'registry_status': registry_status, 'selection': selection, 'environment': environment,
            'evidence': evidence, 'requirements': list(requirements), 'actions': list(actions),
            'review_required': list(_REVIEW.get(output_class, []) if review_required is None else review_required)}


def _evidence(entry):
    status = (entry.get('validation') or {}).get('status')
    found = _EVIDENCE.get(status, 'UNKNOWN')
    check = entry.get('evidence_check')
    if found == 'REAL_VERIFIED' and check is not None and check.get('status') != 'PASS':
        return 'UNKNOWN'  # the recorded evidence no longer matches the current graph
    return found


def _environment(entry, comfy, providers):
    engine = entry.get('engine', 'comfyui')
    if engine == 'comfyui':
        # Reachability alone says nothing about this graph's nodes and models.
        return 'BLOCKED' if comfy is False else 'UNKNOWN'
    state = (providers.get(engine) or {}).get('status')
    return 'UNKNOWN' if state is None else 'READY' if state == 'AVAILABLE' else 'BLOCKED'


def matrix(registry, *, environment=None, providers=None):
    """Build capabilities_v1 from the effective registry and the diagnostics already gathered.

    ``environment`` is api.capabilities' environment_readiness ({'comfyui': {'ready': bool}, ...});
    ``providers`` is diagnose_providers' result. Missing diagnostics leave rows UNKNOWN.
    """
    environment, providers = environment or {}, providers or {}
    tools = {name: (environment.get(name) or {}).get('ready') for name in ('comfyui', 'aseprite', 'ffmpeg')}
    rows = []
    for workflow_id, entry in registry.items():
        output_class, status = entry['output_class'], entry['status']
        requirements = []
        if entry.get('selection') == 'explicit_only' or status != 'ACTIVE':
            requirements.append('EXPLICIT_WORKFLOW_ID')
        if status == 'EXPERIMENTAL':
            requirements.append('ALLOW_EXPERIMENTAL')
        shared = {'registry_status': status, 'selection': entry.get('selection'), 'evidence': _evidence(entry),
                  'environment': _environment(entry, tools['comfyui'], providers)}
        if output_class == 'NONPIXEL_ANIMATION':
            rows.append(_row(output_class, workflow_id, 'CLI_ONLY', 'MOTION_JOB', **{**shared, 'evidence': 'OFFLINE_TESTED',
                             'environment': _ready(tools['ffmpeg'])},
                             requirements=['PINNED_MOTION_JOB', 'PLAN_SHA256', 'ONE_EXISTING_PARENT_IMAGE', 'NEW_OUTPUT_DIRECTORY']))
        elif output_class == 'PIXEL_ANIMATION':
            rows.append(_row(output_class, workflow_id, 'MCP', 'CONTINUE_ANIMATION', **shared, actions=['walk'],
                             requirements=requirements + ['APPROVED_STATIC_MASTER', 'LEGACY_BLUE_TUNIC_PROFILE', 'REVIEWED_MOTION']))
        else:
            if entry.get('engine') == 'rfxgen':
                requirements.append('EXPLICIT_RFX_FILE')
            rows.append(_row(output_class, workflow_id, 'MCP', 'GENERATE', **shared, requirements=requirements))
    # Paths the six MCP tools do not run. Listed so that a host does not try an MCP call for them.
    rows += [
        _row('PIXEL_ANIMATION', None, 'CLI_ONLY', 'PIXEL64_ANIMATION', evidence='OFFLINE_TESTED',
             environment=_ready(None if None in (tools['aseprite'], tools['ffmpeg']) else tools['aseprite'] and tools['ffmpeg']),
             actions=['walk', 'idle', 'attack'],
             requirements=['APPROVED_64PX_STATIC_MASTER', 'ONE_MOTION_VIDEO', 'HUMAN_FRAME_SELECTION']),
        _row('PIXEL_STATIC', None, 'CLI_ONLY', 'STATIC_APPROVAL', evidence='OFFLINE_TESTED', environment=_ready(tools['aseprite']),
             requirements=['HUMAN_REVIEWER', 'ASEPRITE_REVIEW'], review_required=['STATIC_APPROVAL']),
        _row('PIXEL_STATIC', None, 'CLI_ONLY', 'AGENT_EDIT', evidence='OFFLINE_TESTED', environment=_ready(tools['aseprite']),
             requirements=['SESSION_COPY', 'HUMAN_APPROVAL'], review_required=['STATIC_APPROVAL']),
        _row('NONPIXEL_IMAGE', None, 'CLI_ONLY', 'REFERENCE_EDIT', evidence='OFFLINE_TESTED',
             requirements=['EXPLICIT_WORKFLOW_ID', 'ONE_PARENT_IMAGE', 'AUTHORIZATION']),
        _row('SFX', None, 'CLI_ONLY', 'LISTENING_REVIEW', evidence='OFFLINE_TESTED', environment=_ready(tools['ffmpeg']),
             requirements=['HUMAN_LISTENER']),
        _row('BGM', None, 'CLI_ONLY', 'LISTENING_REVIEW', evidence='OFFLINE_TESTED', environment=_ready(tools['ffmpeg']),
             requirements=['HUMAN_LISTENER']),
    ]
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
