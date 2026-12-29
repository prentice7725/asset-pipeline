"""result_v1 state table: a side-effect free reading of engine status plus verified evidence.

``classify`` never reads files and never grants permission. Rows are tried in the order of
docs/factory/asset-engine/engine.md section 2: integrity, unconfirmed execution, running,
blocked, failed, candidates, unknown. Statuses are matched exactly; an unlisted status is
UNKNOWN even when its suffix looks like a review state.

A person's decision has three values: CANDIDATE, ADOPTED, REJECTED. Check results (Pixel Gate,
final gates, listening notes) are shown in ``technical_qa`` and never hide a candidate; only
integrity failures (hashes, containment, damaged outputs) stop a result. ``apply_decisions``
reads the adoption ledger's verdicts by SHA-256.
"""
import re

VERSION = 1
EXECUTIONS = ('COMPLETED', 'RUNNING', 'BLOCKED', 'FAILED', 'UNKNOWN')
REVIEWS = ('NOT_ELIGIBLE', 'CANDIDATE', 'ADOPTED', 'REJECTED')
TECHNICAL_QA = ('PASS', 'FAIL', 'NEEDS_REVIEW', 'NOT_RUN', 'UNKNOWN')
DISPATCH = ('NOT_SENT', 'ATTEMPTED', 'CONFIRMED', 'UNKNOWN', 'NOT_APPLICABLE')
NEXT_ACTIONS = ('INSPECT_EVIDENCE', 'RECONCILE_ONLY', 'POLL', 'FIX_INPUT', 'CHECK_ENVIRONMENT',
                'INSPECT_FAILURE', 'DECIDE', 'USE')
OUTPUT_CLASSES = ('PIXEL_STATIC', 'PIXEL_ANIMATION', 'NONPIXEL_IMAGE', 'SFX', 'BGM', 'MODEL_3D',
                  'NONPIXEL_ANIMATION')  # PIXEL_ANIMATION: Pixel64 builds
AUDIO_CLASSES = ('SFX', 'BGM')
USAGES = ('DIAGNOSTIC', 'CANDIDATE', 'ADOPTED')
ROLES = ('SOURCE', 'PREVIEW', 'OPAQUE_MASTER', 'TRANSPARENT_DELIVERY', 'IMAGE', 'AUDIO_ORIGINAL',
         'AUDIO_WAV', 'FRAME', 'SHEET', 'TIMING', 'GODOT', 'PHASER', 'REPORT', 'MODEL_SOURCE', 'MODEL_BAKED', 'MODEL_GLB')
RESULT_KEYS = ('version', 'execution', 'engine_status', 'technical_qa', 'review', 'dispatch',
               'artifacts', 'blocked_reason', 'next_actions', 'game_ready')
ARTIFACT_KEYS = ('id', 'role', 'path', 'sha256', 'bytes', 'usage', 'bundle_id')

# Receipt states RESERVED and DISPATCH_STARTED are in flight too: a later state replaces them.
IN_FLIGHT = ('STARTING', 'RUNNING', 'QUEUE_STARTED', 'QUEUED', 'RESERVED', 'DISPATCH_STARTED')
# Engine statuses of a finished visual run. All of them are candidates for a person to decide.
VISUAL_REVIEW = ('PIXEL_GATE_REVIEW_REQUIRED', 'RESOLUTION_REVIEW_REQUIRED', 'EXPORT_READY_REVIEW_REQUIRED',
                 'CANDIDATE_READY_REVIEW_REQUIRED', 'CANDIDATE_REVIEW_REQUIRED')
AUDIO_REVIEW = ('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED',)
# Evidence that defaults to "verified" when a reader omits it and blocks when it is false.
INTEGRITY = (('contained', 'OUTSIDE_ROOT'), ('source_intact', 'SOURCE_TAMPERED'),
             ('outputs_intact', 'OUTPUT_DAMAGED'), ('parent_hash_matches', 'PARENT_HASH_MISMATCH'),
             ('delivery_source_matches', 'DELIVERY_SOURCE_MISMATCH'), ('bundle_valid', 'BUNDLE_INVALID'))
# Which artifact usage a result may carry. Diagnostics may accompany any result.
USAGE_REVIEWS = {'CANDIDATE': REVIEWS[1:], 'ADOPTED': ('ADOPTED',)}
# Fixed, path-free explanations. Text from evidence or exceptions is never copied into a result.
DETAILS = {
    'OUTSIDE_ROOT': 'A referenced path is outside the configured roots.',
    'OUTSIDE_RUN': 'A file is outside its run folder and any verified delivery folder.',
    'SOURCE_TAMPERED': 'A source no longer matches its recorded hash.',
    'OUTPUT_DAMAGED': 'A required output is missing or damaged.',
    'PARENT_HASH_MISMATCH': 'The parent image no longer matches the recorded hash.',
    'DELIVERY_SOURCE_MISMATCH': 'The delivery file was not derived from the stated master.',
    'BUNDLE_INVALID': 'The output bundle does not match its plan.',
    'INVALID_EVIDENCE': 'Evidence is present but not in a recognized form.',
    'INVALID_APPROVAL': 'An approval record is present but not valid for this role.',
    'MISSING_ARTIFACT': 'No file matches the requested role.',
    'AMBIGUOUS_ARTIFACT': 'More than one file matches the requested role without an identifier.',
    'DUPLICATE_ARTIFACT_ID': 'Two artifacts share one identifier.',
    'INVALID_ARTIFACT': 'An artifact record is malformed.',
    'INVALID_REQUEST': 'The selection request is malformed.',
    'INCOMPLETE_BUNDLE': 'The bundle lacks a requested role.',
    'MISSING_FILE': 'A recorded file does not exist.',
    'HASH_MISMATCH': 'A file does not match its recorded hash.',
    'SIZE_MISMATCH': 'A file does not match its recorded size.',
    'DISPATCH_UNCONFIRMED': 'The run started but no evidence shows it is alive or finished.',
    'PRECONDITION': 'A precondition is missing; nothing was produced.',
    'UNAVAILABLE': 'A required tool or service is unavailable.',
    'FAILED': 'The run failed.',
    'FINAL_GATE_FAILED': 'A required final gate failed.',
    'UNKNOWN_STATUS': 'The recorded status is not in the result contract.',
    'UNKNOWN_OUTPUT_CLASS': 'The output class is not in the result contract.',
    'MISSING_EVIDENCE': 'Required evidence is missing.',
    'READER_NOT_REGISTERED': 'No verifier is registered for this record kind.',
    'READER_CONTRACT': 'The verifier returned a malformed result.',
    'UNVERIFIED_RECORD': 'The record could not be verified.',
    'MISSING_RECORD': 'The record does not exist.',
    'INCOMPLETE_SESSION': 'An edit session was interrupted; it cannot be finished or reused.',
}
_CODE = re.compile(r'[A-Z][A-Z0-9_]{0,63}\Z')
_SHA256 = re.compile(r'[0-9a-f]{64}\Z')


def reason(code, stage):
    return {'code': code, 'stage': stage, 'detail': DETAILS.get(code, 'See the run evidence.')}


def _code(value, default):
    return value if isinstance(value, str) and _CODE.match(value) else default


def _result(raw, execution, review, action, evidence, blocked=None, technical_qa=None):
    gate = evidence.get('final_gate')
    dispatch = evidence.get('dispatch')
    return {
        'version': VERSION,
        'execution': execution,
        'engine_status': raw if isinstance(raw, str) else None,
        'technical_qa': technical_qa or (gate if isinstance(gate, str) and gate in TECHNICAL_QA else 'UNKNOWN'),
        'review': review,
        'dispatch': dispatch if isinstance(dispatch, str) and dispatch in DISPATCH else 'UNKNOWN',
        'artifacts': [],
        'blocked_reason': blocked,
        'next_actions': [action],
        'game_ready': review == 'ADOPTED',
    }


def classify(raw_status, output_class, evidence):
    """Return a result_v1 without artifacts for one recorded status and its verified evidence."""
    evidence = evidence if isinstance(evidence, dict) else {}

    def stop(execution, action, code, stage, **extra):
        return _result(raw_status, execution, 'NOT_ELIGIBLE', action, evidence, reason(code, stage), **extra)

    # 1. Tampering, containment and damaged outputs outrank everything, approvals included.
    for key, code in INTEGRITY:
        if key in evidence and evidence[key] is not True:
            if evidence[key] is False:
                return stop('BLOCKED', 'INSPECT_EVIDENCE', code, 'INTEGRITY')
            return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'INVALID_EVIDENCE', 'EVIDENCE')
    if 'matched' in evidence:
        matched = evidence['matched']
        if isinstance(matched, bool) or not isinstance(matched, int) or matched < 0:
            return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'INVALID_EVIDENCE', 'EVIDENCE')
        if matched != 1:
            return stop('BLOCKED', 'INSPECT_EVIDENCE',
                        'AMBIGUOUS_ARTIFACT' if matched else 'MISSING_ARTIFACT', 'ARTIFACT_SELECTION')
    approval = evidence.get('approval')
    if approval is not None and approval != 'VALID_FOR_ROLE':
        return stop('BLOCKED', 'INSPECT_EVIDENCE', 'INVALID_APPROVAL', 'APPROVAL')

    if not isinstance(output_class, str) or output_class not in OUTPUT_CLASSES:
        return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'UNKNOWN_OUTPUT_CLASS', 'EVIDENCE')
    if not isinstance(raw_status, str):
        return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'UNKNOWN_STATUS', 'EVIDENCE')

    # 2-3. In flight: only matching liveness evidence keeps a run RUNNING.
    if raw_status in IN_FLIGHT:
        if evidence.get('live') is True:
            return _result(raw_status, 'RUNNING', 'NOT_ELIGIBLE', 'POLL', evidence)
        return stop('UNKNOWN', 'RECONCILE_ONLY', 'DISPATCH_UNCONFIRMED', 'DISPATCH')

    # 4. Nothing was produced.
    if raw_status == 'UNAVAILABLE':
        return stop('BLOCKED', 'CHECK_ENVIRONMENT', 'UNAVAILABLE', 'PRECONDITION')
    if raw_status == 'BLOCKED':
        environment = evidence.get('blocked_kind') == 'ENVIRONMENT'
        return stop('BLOCKED', 'CHECK_ENVIRONMENT' if environment else 'FIX_INPUT',
                    _code(evidence.get('original_error'), 'PRECONDITION'), 'PRECONDITION')

    # 5. A recorded failure. A failed check on a finished run does not hide the candidate: it is
    # reported in technical_qa and the person decides.
    gate = evidence.get('final_gate')
    if raw_status == 'FAILED':
        return stop('FAILED', 'INSPECT_FAILURE', _code(evidence.get('original_error'), 'FAILED'),
                    _code(evidence.get('stage'), 'EXECUTION'))
    known = raw_status in VISUAL_REVIEW or raw_status in AUDIO_REVIEW
    if known and gate is not None and gate not in TECHNICAL_QA:
        return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'INVALID_EVIDENCE', 'EVIDENCE', technical_qa='UNKNOWN')

    audio = output_class in AUDIO_CLASSES
    # 6. Finished runs are candidates. An older approval record that still validates counts as adopted.
    if (raw_status in VISUAL_REVIEW and not audio) or (raw_status in AUDIO_REVIEW and audio):
        listening = evidence.get('listening')
        if audio and listening not in (None, 'LISTENED', 'HOLD'):
            return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'INVALID_EVIDENCE', 'EVIDENCE')
        if approval == 'VALID_FOR_ROLE':
            return _result(raw_status, 'COMPLETED', 'ADOPTED', 'USE', evidence)
        return _result(raw_status, 'COMPLETED', 'CANDIDATE', 'DECIDE', evidence)

    # 7. Unlisted status, or a status that does not belong to this output class.
    return stop('UNKNOWN', 'INSPECT_EVIDENCE', 'UNKNOWN_STATUS', 'EVIDENCE')


def apply_decisions(result, decisions):
    """Apply the adoption ledger to a finished result.

    ``decisions`` maps SHA-256 to ADOPTED or REJECTED. A decision counts only for the exact bytes
    it was made on: a changed file has another hash and is a candidate again. One adopted
    candidate adopts the result; otherwise one rejected candidate rejects it.
    """
    validate_result(result)
    if result['execution'] != 'COMPLETED' or not decisions:
        return result
    rows = [row for row in result['artifacts'] if row['usage'] != 'DIAGNOSTIC']
    verdicts = {decisions.get(row['sha256']) for row in rows}
    if 'ADOPTED' in verdicts:
        review, action = 'ADOPTED', 'USE'
    elif 'REJECTED' in verdicts and result['review'] != 'ADOPTED':
        review, action = 'REJECTED', 'FIX_INPUT'
    else:
        return result
    artifacts = [{**row, 'usage': 'ADOPTED'} if review == 'ADOPTED' and decisions.get(row['sha256']) == 'ADOPTED'
                 else dict(row) for row in result['artifacts']]
    return validate_result({**result, 'review': review, 'next_actions': [action], 'artifacts': artifacts,
                            'game_ready': review == 'ADOPTED'})


def blocked(result, code, stage, *, execution='BLOCKED', action='INSPECT_EVIDENCE'):
    """Copy ``result`` as a stopped result. The recorded engine status is kept as evidence."""
    return {**result, 'execution': execution, 'review': 'NOT_ELIGIBLE', 'artifacts': [],
            'blocked_reason': reason(code, stage), 'next_actions': [action], 'game_ready': False}


def attach(result, selection):
    """Return ``result`` with a selection's artifacts, or stopped if the selection failed.

    A result that already stopped keeps its own cause. Candidates and approved bytes are
    refused on results whose review state does not allow them.
    """
    validate_result(result)
    failure = selection['blocked_reason']
    if failure is not None:
        if result['execution'] != 'COMPLETED':
            return {**result, 'artifacts': []}
        return blocked(result, failure['code'], failure['stage'])
    for row in selection['artifacts']:
        allowed = USAGE_REVIEWS.get(row['usage'])
        if allowed is not None and (result['execution'] != 'COMPLETED' or result['review'] not in allowed):
            raise ValueError(f"{row['usage']} artifact cannot accompany "
                             f"{result['execution']}/{result['review']}")
    attached = {**result, 'artifacts': [dict(row) for row in selection['artifacts']]}
    validate_result(attached)
    return attached


def validate_artifact(row):
    if not isinstance(row, dict) or set(row) != set(ARTIFACT_KEYS):
        raise ValueError('artifact keys')
    if not isinstance(row['id'], str) or not row['id']:
        raise ValueError('artifact id')
    if row['role'] not in ROLES or row['usage'] not in USAGES:
        raise ValueError('artifact role or usage')
    if not isinstance(row['path'], str) or not row['path'] or '\x00' in row['path']:
        raise ValueError('artifact path')
    if not isinstance(row['sha256'], str) or not _SHA256.match(row['sha256']):
        raise ValueError('artifact sha256')
    if isinstance(row['bytes'], bool) or not isinstance(row['bytes'], int) or row['bytes'] < 0:
        raise ValueError('artifact bytes')
    if row['bundle_id'] is not None and (not isinstance(row['bundle_id'], str) or not row['bundle_id']):
        raise ValueError('artifact bundle_id')


def validate_result(result):
    """Raise ValueError unless ``result`` is a well-formed result_v1."""
    if not isinstance(result, dict) or set(result) != set(RESULT_KEYS):
        raise ValueError('result_v1 keys')
    if result['version'] != VERSION or result['game_ready'] is not (result['review'] == 'ADOPTED'):
        raise ValueError('result_v1 version or game_ready')
    for key, allowed in (('execution', EXECUTIONS), ('review', REVIEWS),
                         ('technical_qa', TECHNICAL_QA), ('dispatch', DISPATCH)):
        if not isinstance(result[key], str) or result[key] not in allowed:
            raise ValueError(f'result_v1 {key}')
    if result['engine_status'] is not None and not isinstance(result['engine_status'], str):
        raise ValueError('result_v1 engine_status')
    actions = result['next_actions']
    if (not isinstance(actions, list) or not actions
            or any(not isinstance(a, str) or a not in NEXT_ACTIONS for a in actions)):
        raise ValueError('result_v1 next_actions')
    cause = result['blocked_reason']
    if cause is not None and (not isinstance(cause, dict) or set(cause) != {'code', 'stage', 'detail'}
                              or any(not isinstance(v, str) or not v for v in cause.values())):
        raise ValueError('result_v1 blocked_reason')
    if result['execution'] != 'COMPLETED' and result['review'] != 'NOT_ELIGIBLE':
        raise ValueError('result_v1 review without completion')
    if not isinstance(result['artifacts'], list):
        raise ValueError('result_v1 artifacts')
    for row in result['artifacts']:
        validate_artifact(row)
    if len({row['id'] for row in result['artifacts']}) != len(result['artifacts']):
        raise ValueError('result_v1 artifact ids')
    return result
