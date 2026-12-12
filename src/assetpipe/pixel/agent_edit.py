"""불투명 Pixel64 마스터의 일회성 편집 세션과 연결 검증."""
import hashlib
import json
import struct
import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from .._ported.pixel_gate.analyzer import _parse_color
from ..manifests import now, write, write_new
from ..paths import resolve_path
from ..pipelines.pixel_static import manifest_gate_palette
from ..pipelines.pixel_static.approval import digest, validate_run
from . import edit
from .palette import load_palette_file

KIND = 'PIXEL64_AGENT_EDIT'
PASS = 'PASS_REVIEW_REQUIRED'
SIZE = (64, 64)


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _image(path):
    with Image.open(path) as image:
        if image.format != 'PNG' or image.n_frames != 1:
            raise ValueError('단일 프레임 PNG가 필요합니다')
        return image.convert('RGBA')


def _colors(image):
    return {rgba[:3] for _, rgba in image.getcolors(maxcolors=image.width * image.height) if rgba[3] == 255}


def load_opaque_master(path):
    image = _image(path)
    if image.size != SIZE or image.getextrema()[3] != (255, 255):
        raise ValueError('불투명 64×64 마스터가 필요합니다')
    return image


def _seconds(session, end):
    elapsed = (datetime.fromisoformat(end) - datetime.fromisoformat(session['started_at'])).total_seconds()
    if elapsed < 0:
        raise ValueError('세션 시각 오류')
    return elapsed


def _report(path, resolver=None):
    path = resolve_path(path, resolver)
    raw = path.read_bytes()
    report = json.loads(raw)
    sha = hashlib.sha256(raw).hexdigest()
    if report['kind'] not in (KIND, edit.KIND) or report['status'] != PASS or report['review'] != 'HUMAN_REQUIRED':
        raise ValueError('통과한 편집 보고서가 필요합니다')
    gates = report.get('gates', {})
    if (not gates.get('size') or gates.get('colors_outside_palette') != 0 or gates.get('changed_in_protected') != 0
            or (report['kind'] == KIND and (not gates.get('fully_opaque') or gates.get('changed_outside_allowed') != 0
                or gates.get('changed_pixels', 0) < 1 or gates.get('aseprite_roundtrip', 'PASS') != 'PASS'))
            or (report['kind'] == edit.KIND and (not gates.get('alpha_binary') or not gates.get('foreground_present')
                or not gates.get('transparent_rgb_zero') or gates.get('changed_outside_mask') != 0))):
        raise ValueError('편집 보고서의 게이트 불일치')
    for key in ('source', 'output'):
        if digest(report[key], resolver) != report[key + '_sha256']:
            raise ValueError(f'편집 파일 변경: {key}')
    if report['kind'] == KIND:
        session_path = resolve_path(path.parent / 'session.json', resolver)
        session = _read(session_path)
        if (session.get('kind') != KIND + '_SESSION' or session['status'] != 'CLOSED'
                or digest(session_path, resolver) != report['session_sha256']
                or _read(resolve_path(path.parent / 'report_hash.json', resolver))['sha256'] != sha
                or any(report[k] != v for k, v in session.items() if k not in ('kind', 'status'))
                or report['agent_session_seconds'] != _seconds(session, report['finished_at'])
                or resolve_path(report['output'], resolver) != path.parent / 'result/edited.png'):
            raise ValueError('세션 또는 보고서 변경')
    elif resolve_path(report['output'], resolver) != path.parent / 'edited.png':
        raise ValueError('마스크 편집 출력 경로 오류')
    elif digest(report['spec'], resolver) != report['spec_sha256']:
        raise ValueError('편집 명세 변경')
    return report, {'report': str(path), 'report_sha256': sha, 'source_sha256': report['source_sha256'],
                    'output': report['output'], 'output_sha256': report['output_sha256'],
                    'agent_session_seconds': report['agent_session_seconds'] if report['kind'] == KIND else None}


def validate_chain(paths, source_sha, resolver=None):
    chain = []
    for path in paths:
        report, link = _report(path, resolver)
        if link['source_sha256'] != source_sha or any(old['report'] == link['report'] for old in chain):
            raise ValueError('편집 보고서 연결 오류')
        if report['kind'] == KIND:
            prev = chain[-1] if chain else {}
            if (report['previous_report'], report['previous_report_sha256']) != (prev.get('report'), prev.get('report_sha256')):
                raise ValueError('이전 보고서 불일치')
        chain.append(link)
        source_sha = link['output_sha256']
    return chain


def begin(run, *, reason, editor, editor_version, created_by, from_report=None,
          allowed_rects=(), protected=(), palette_file=None):
    if editor != 'aseprite-ai-artist' or not all(isinstance(s, str) and s.strip() for s in (reason, editor_version, created_by)):
        raise ValueError('사유, 편집기, 버전, 작성자가 필요합니다')
    run = resolve_path(run)
    manifest, evidence = validate_run(run / 'run_manifest.json')
    source = Path(evidence['export'])
    previous = {}
    if from_report:
        load_opaque_master(source)
        _, previous = _report(from_report)
        source = resolve_path(previous['output'])
    image = load_opaque_master(source)
    sha = digest(source)
    if sha != previous.get('output_sha256', evidence['export_sha256']):
        raise ValueError('원본 변경')
    explicit = load_palette_file(palette_file) if palette_file else None
    colors = explicit['colors'] if explicit else manifest_gate_palette(manifest)
    palette = {_parse_color(c) for c in colors} if colors else _colors(image)
    session = {
        'kind': KIND + '_SESSION', 'schema_version': 1, 'status': 'OPEN',
        'source': str(source), 'source_sha256': sha, 'previous_report': previous.get('report'),
        'previous_report_sha256': previous.get('report_sha256'), 'reason': reason,
        'editor': editor, 'editor_version': editor_version, 'created_by': created_by,
        'allowed_rects': [edit._rect(list(r), SIZE, 'allowed') for r in allowed_rects],
        'protected_rects': [edit._rect(list(r), SIZE, 'protected') for r in protected],
        'palette': sorted(palette), 'palette_file': explicit, 'started_at': now(),
    }
    root = run / '080_agent_edit'
    if root.resolve() != root:
        raise ValueError('세션 경로 오류')
    root.mkdir(exist_ok=True)
    sessions = (p.parent.name.split('_')[0] for p in root.glob('*_*/session.json'))
    number = 1 + max((int(n) for n in sessions if n.isdigit()), default=0)
    folder = root / f'{number:02d}_fix'
    folder.mkdir()
    work = folder / 'work'
    work.mkdir()
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError('복사 중 원본 변경')
    for name in ('source.png', 'edit.png'):
        (work / name).write_bytes(data)
    write_new(folder / 'session.json', session)
    write_new(folder / 'open_hash.json', {'sha256': digest(folder / 'session.json')})
    return folder


def _flatten(path, result, provider, report):
    # 첫 프레임의 레이어 청크에서 표시 플래그를 읽고 실제 합성은 Aseprite에 맡긴다.
    with path.open('rb') as stream:
        magic, frames = struct.unpack_from('<HH', stream.read(128), 4)
        report['frames'] = frames
        if magic != 0xA5E0 or frames != 1:
            raise ValueError('단일 프레임 Aseprite 파일이 필요합니다')
        _, tag, old_count, _, count = struct.unpack('<IHHII', stream.read(16))
        if tag != 0xF1FA:
            raise ValueError('프레임 헤더 오류')
        layers = []
        for _ in range(count or old_count):
            start = stream.tell()
            length, kind = struct.unpack('<IH', stream.read(6))
            if length < 6:
                raise ValueError('청크 길이 오류')
            if kind == 0x2004:
                layers.append(struct.unpack('<H', stream.read(2))[0])
            stream.seek(start + length)
    report.update(layers=len(layers), hidden_layers=sum(not (flags & 1) for flags in layers))
    output = result / 'flattened.png'
    subprocess.run([str(provider.executable.path), '--batch', str(path), '--save-as', str(output)],
                   check=True, capture_output=True, timeout=120)
    return output


def _measure(before, after, session, report, result):
    old, new = _colors(before), _colors(after)
    gates = report['gates']
    gates.update(size=after.size == SIZE, fully_opaque=after.getextrema()[3] == (255, 255),
                 colors_outside_palette=len(new - set(map(tuple, session['palette']))))
    report.update(opaque_colors_before=len(old), opaque_colors_after=len(new))
    if not gates['size']:
        return False
    a, b = np.asarray(before), np.asarray(after)
    changed = (a != b).any(axis=2)
    ys, xs = np.nonzero(changed)
    report['changed_pixels'] = gates['changed_pixels'] = int(changed.sum())
    report['changed_bbox'] = [int(xs.min()), int(ys.min()), int(xs.max()+1), int(ys.max()+1)] if xs.size else None
    preview = result / 'review_preview.png'
    edit._preview(a, b, changed, preview)
    report['review_preview'] = str(preview)
    for key, gate in [('allowed_rects', 'changed_outside_allowed'), ('protected_rects', 'changed_in_protected')]:
        mask = np.zeros_like(changed)
        for rect in session[key]:
            mask |= edit._rect_mask(rect, changed.shape)
        if key == 'allowed_rects' and session[key]:
            mask = ~mask
        gates[gate] = int((changed & mask).sum())
    return (gates['fully_opaque'] and gates['changed_pixels'] > 0 and not gates['colors_outside_palette']
            and not gates['changed_outside_allowed'] and not gates['changed_in_protected'])


def session_state(session, resolver=None):
    """Read-only check for a session a vanished process left half finished.

    OPEN with a result folder, CLOSED without its report, or a missing hash record cannot be
    finished or continued; the source and whatever was written stay as evidence.
    """
    folder = resolve_path(session, resolver)
    data = _read(folder / 'session.json')
    status = data.get('status')
    report, report_hash = (folder / 'edit_report.json').exists(), (folder / 'report_hash.json').exists()
    reasons = []
    if data.get('kind') != KIND + '_SESSION' or status not in ('OPEN', 'CLOSED'):
        reasons.append('SESSION_RECORD_INVALID')
    if not (folder / 'open_hash.json').exists():
        reasons.append('OPEN_HASH_MISSING')
    if status == 'OPEN' and ((folder / 'result').exists() or report or report_hash):
        reasons.append('OPEN_WITH_RESULT')
    if status == 'CLOSED' and not report:
        reasons.append('CLOSED_WITHOUT_REPORT')
    if report and not report_hash:
        reasons.append('REPORT_HASH_MISSING')
    return {'state': 'INCOMPLETE_SESSION' if reasons else status, 'reasons': reasons}


def finish(session, edited, *, aseprite=False, root=Path('.')):
    folder = resolve_path(session)
    path = folder / 'session.json'
    data = _read(path)
    state = session_state(folder)
    if state['state'] == 'INCOMPLETE_SESSION':
        # 중단된 세션은 다시 종료하거나 이어 쓰지 않는다. 남은 파일은 증거로 둔다.
        raise ValueError('INCOMPLETE_SESSION: ' + ', '.join(state['reasons']) + '; start a new session')
    if data['kind'] != KIND + '_SESSION' or data['status'] != 'OPEN':
        raise ValueError('열린 세션이 필요합니다')
    if (folder / 'edit_report.json').exists() or (folder / 'report_hash.json').exists():
        raise FileExistsError('이미 종료된 세션입니다')
    result = folder / 'result'
    result.mkdir()  # 동시에 두 번 종료할 수 없다.
    report = {**data, 'kind': KIND, 'status': 'FAIL', 'review': 'HUMAN_REQUIRED', 'gates': {},
              'output': None, 'output_sha256': None, 'changed_pixels': None, 'changed_bbox': None,
              'opaque_colors_before': None, 'opaque_colors_after': None}
    try:
        if digest(path) != _read(folder / 'open_hash.json')['sha256']:
            raise ValueError('세션 변경')
        work = folder / 'work'
        file = resolve_path(edited)
        if work.resolve() != work or not file.is_relative_to(work) or file.suffix.lower() not in ('.png', '.aseprite'):
            raise ValueError('work/ 내부의 PNG 또는 Aseprite 파일만 허용됩니다')
        source = work / 'source.png'
        if digest(source) != data['source_sha256'] or digest(data['source']) != data['source_sha256']:
            raise ValueError('원본 변경')
        if data['previous_report'] and _report(data['previous_report'])[1]['report_sha256'] != data['previous_report_sha256']:
            raise ValueError('이전 보고서 변경')
        before = load_opaque_master(source)
        if aseprite or file.suffix.lower() == '.aseprite':
            from .._ported.config import load_config
            from ..providers.aseprite import AsepriteProvider
            provider = AsepriteProvider(load_config(Path(root) / 'config/pipeline.yaml'))
        if file.suffix.lower() == '.aseprite':
            file = _flatten(file, result, provider, report)
        after = _image(file)
        output = result / 'edited.png'
        after.save(output)
        report.update(output=str(output), output_sha256=digest(output))
        if not _measure(before, after, data, report, result):
            raise ValueError(f"편집 게이트 실패: {report['gates']}")
        if aseprite:
            report['gates']['aseprite_roundtrip'] = 'FAIL'
            export = provider.export([output], result / 'aseprite', folder.name)
            write_new(result / 'aseprite_roundtrip.json', export)
            if export['status'] != 'PASS':
                raise ValueError('Aseprite RGBA 왕복 실패')
            report['gates']['aseprite_roundtrip'] = 'PASS'
        report['status'] = PASS
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        data['status'] = 'CLOSED'
        write(path, data)
        report['session_sha256'] = digest(path)
        report['finished_at'] = now()
        try:
            report['agent_session_seconds'] = _seconds(data, report['finished_at'])
        except (ValueError, KeyError, TypeError):
            report.update(status='FAIL', error='세션 시각 오류', agent_session_seconds=None)
        write_new(folder / 'edit_report.json', report)
        write_new(folder / 'report_hash.json', {'sha256': digest(folder / 'edit_report.json')})
    if report['status'] != PASS:
        raise ValueError(report['error'])
    return report
