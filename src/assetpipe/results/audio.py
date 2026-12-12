"""result_v1 reader for SFX and BGM runs.

Read-only. The existing receipt validators decide whether a candidate is technically intact;
only a listening record a person submitted for exactly this receipt counts as listened. Nothing
here promotes a contract test to real-generation evidence or to approval for game use.
"""
import json
from pathlib import Path

from ..manifests import execution
from . import artifacts as selection
from .state import USAGE_REVIEWS, attach, blocked, classify

ROLES = {'ORIGINAL_FLAC': 'AUDIO_ORIGINAL', 'PCM_WAV': 'AUDIO_WAV', 'SYNTH_PARAMS_RFX': 'SOURCE'}
RECEIPTS = {'SFX': ('clip_receipt.json', 'AUDIO_LISTENING_REVIEW'), 'BGM': ('bgm_receipt.json', 'BGM_LISTENING_REVIEW')}
OUTCOMES = {'AUDIO_LISTENING_REVIEW_PASS': 'LISTENED', 'AUDIO_LISTENING_REVIEW_HOLD': 'HOLD',
            'AUDIO_LISTENING_REVIEW_REJECT': 'HOLD'}


def _load(path):
    value = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError('Record is not a JSON object')
    return value


def _listening(folder, kind, receipt, fingerprint):
    """LISTENED or HOLD for a valid human record bound to this receipt, INVALID otherwise."""
    path = folder / 'listening_review.json'
    if not path.exists():
        return None
    try:
        review = _load(path)
    except (OSError, ValueError):
        return 'INVALID'
    checks = review.get('checks')
    outcome = OUTCOMES.get(review.get('status'))
    if (outcome is None or review.get('type') != kind or review.get('listened') is not True
            or review.get('receipt_sha256') != fingerprint or review.get('game_ready') is not False
            or any(review.get(key) != receipt.get(key) for key in ('project_id', 'asset_id'))
            or any(not isinstance(review.get(key), str) or not review[key].strip() for key in ('reviewed_by', 'reason'))
            or not isinstance(checks, dict) or not checks or any(type(value) is not bool for value in checks.values())
            or (outcome == 'LISTENED' and not all(checks.values()))):
        return 'INVALID'
    return outcome


def read_audio_run(record, *, resolver, role=None):
    """Summarize one SFX or BGM run_manifest.json.

    ``role`` defaults to AUDIO_WAV. The FLAC original and the WAV are different roles; a synth
    run has a .rfx source and a WAV and is never asked for a FLAC.
    """
    manifest = _load(record)
    output_class = manifest.get('output_class')
    if output_class not in RECEIPTS:
        raise ValueError('Not an audio run')
    run = Path(record).parent
    folder = run / '020_audio'
    receipt_name, review_kind = RECEIPTS[output_class]
    state = execution.assess(run)
    evidence = dict(state['evidence']) if state['recorded'] else {}
    raw = state['raw_status'] if state['recorded'] else manifest.get('status')
    receipt, items, unverified = None, [], False
    receipt_path = folder / receipt_name
    if receipt_path.exists():
        try:
            receipt = _load(resolver(receipt_path))
        except ValueError:
            evidence['outputs_intact'] = False
    synth = bool(receipt) and receipt.get('engine') == 'rfxgen'
    if synth or (manifest.get('workflow') or {}).get('engine') == 'rfxgen':
        # A local render has no queue: it either ran (invocation record) or it did not.
        evidence['dispatch'] = 'CONFIRMED' if (run / '010_generation/rfxgen_invocation.json').exists() else 'NOT_SENT'
    statuses = [row.get('status') for row in manifest.get('qa_results', []) if isinstance(row, dict)]
    if 'FAIL' in statuses:
        evidence['final_gate'] = 'FAIL'
    if raw == 'AUDIO_CANDIDATE_READY_REVIEW_REQUIRED' and evidence.get('outputs_intact') is not False:
        from ..audio import bgm, sfx
        try:
            _, receipt, fingerprint = (sfx if output_class == 'SFX' else bgm).validate_receipt(run, resolver)
        except (ValueError, LookupError, TypeError):
            evidence['outputs_intact'] = False
        except OSError:
            unverified = True  # ffprobe/ffmpeg missing: the candidate cannot be re-checked here
        else:
            evidence.setdefault('final_gate', 'PASS')
            listening = _listening(folder, review_kind, receipt, fingerprint)
            if listening is not None:
                evidence['listening'] = listening
    result = classify(raw, output_class, evidence)
    if unverified:
        return blocked(result, 'UNVERIFIED_RECORD', 'EVIDENCE', execution='UNKNOWN')
    if result['execution'] not in ('COMPLETED', 'FAILED') or not receipt:
        return result
    main = ('CANDIDATE' if result['review'] in USAGE_REVIEWS['CANDIDATE'] else
            'REVIEW_ONLY' if result['execution'] == 'COMPLETED' else 'DIAGNOSTIC')
    side = 'REVIEW_ONLY' if result['execution'] == 'COMPLETED' else 'DIAGNOSTIC'
    for index, row in enumerate(receipt.get('artifacts') or []):
        audio_role = ROLES.get(row.get('role'))
        if audio_role is None:
            continue
        usage = main if audio_role == 'AUDIO_WAV' else side
        try:
            items.append(selection.describe(f'{audio_role.lower()}-{index}', audio_role, row['path'], usage,
                                            resolver=resolver, within=[run], expected_sha256=row.get('sha256')))
        except (selection.ArtifactError, LookupError, TypeError) as error:
            if result['execution'] == 'FAILED':
                continue
            return blocked(result, getattr(error, 'code', 'INVALID_ARTIFACT'), 'INTEGRITY')
    if result['execution'] == 'FAILED' or main != 'CANDIDATE':
        return attach(result, {'artifacts': items, 'blocked_reason': None})
    chosen = selection.select_artifacts(items, role or 'AUDIO_WAV', resolver=resolver, within=[run])
    if chosen['blocked_reason'] is None:
        chosen['artifacts'] += [row for row in items if row['usage'] == 'REVIEW_ONLY']
    return attach(result, chosen)
