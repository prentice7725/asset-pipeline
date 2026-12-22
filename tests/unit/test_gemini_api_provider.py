"""Gemini API provider against a local HTTP server; no key is read and nothing leaves this machine."""
import base64
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image
import pytest

from assetpipe import api
from assetpipe.api import route_brief
from assetpipe.brief import make
from assetpipe.factory.variant import variant_brief
from assetpipe.providers import create_provider, gemini_api
from assetpipe.providers.gemini_api import choose_aspect_ratio, choose_image_size, credentials
from assetpipe.providers.base import ProviderFailed
from assetpipe.registry import load_registry
from tests.unit.test_cli_providers import Sandbox
from tests.unit.test_project_portrait import environment_wall

ROOT = Path(__file__).resolve().parents[2]
KEY = 'AIzaTESTKEY-not-real-0123456789'


def image_bytes(size=(1376, 768), kind='JPEG', color=(90, 120, 150)):
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, kind)
    return buffer.getvalue()


def image_part(data, **extra):
    return {'inlineData': {'mimeType': 'image/jpeg', 'data': base64.b64encode(data).decode()}, **extra}


def answer(*parts, finish='STOP', **extra):
    return {'candidates': [{'content': {'parts': list(parts)}, 'finishReason': finish}], 'modelVersion': 'gemini-nano-banana-3',
            'responseId': 'resp-1', 'usageMetadata': {'promptTokenCount': 10, 'totalTokenCount': 1130}, **extra}


class FakeGemini:
    def __init__(self):
        self.requests = []
        self.probe = (200, {'name': 'models/gemini-nano-banana-3'}, {})
        self.reply = (200, answer(image_part(image_bytes())), {})
        self.delay = threading.Event()
        self.hold = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, reply):
                status, value, headers = reply
                body = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(status)
                for name, text in {'Content-Length': str(len(body)), **headers}.items():
                    self.send_header(name, text)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                fake.requests.append(('GET', self.path, dict(self.headers), None))
                self._send(fake.probe)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                fake.requests.append(('POST', self.path, dict(self.headers), body))
                if fake.hold:
                    fake.delay.wait(5)
                    return
                self._send(fake.reply)

            def log_message(self, *args):
                pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/v1beta/models/'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def posts(self):
        return [row for row in self.requests if row[0] == 'POST']

    def close(self):
        self.delay.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def gemini(monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(gemini_api, 'API_ROOT', fake.url)
    monkeypatch.setattr(gemini_api, 'find_key', lambda names, env_file: (KEY, {'name': names[0], 'source': 'PROCESS_ENV'}))
    yield fake
    fake.close()


@pytest.fixture
def box(tmp_path, monkeypatch):
    return Sandbox(tmp_path, monkeypatch)


def text_brief(resolution=None):
    value = make(asset_id='fox', output_class='NONPIXEL_IMAGE', prompt='fox scout')
    value['workflow_preferences'] = {'id': 'nano_banana_3', 'allow_experimental': True}
    value['constraints']['resolution'] = resolution
    return value


def edit_brief(tmp_path, *, references=0, size=(1280, 720), resolution=None):
    paths = []
    for index in range(references + 1):
        paths.append(tmp_path / f'ref{index}.png')
        Image.new('RGB', size, (index * 20, 60, 90)).save(paths[-1])
    value = make(asset_id='fox', output_class='NONPIXEL_IMAGE', prompt='add a blue cloak', reference=str(paths[0]))
    value['source']['references'] = [str(p) for p in paths[1:]]
    value['workflow_preferences'] = {'id': 'nano_banana_3_edit', 'allow_experimental': True}
    value['constraints']['resolution'] = resolution
    return value, paths


def all_text(folder):
    return ''.join(p.read_text(encoding='utf-8', errors='replace') for p in Path(folder).rglob('*')
                   if p.suffix in {'.json', '.txt', '.log'})


# ---------- registry and routing ----------
def test_entries_are_experimental_explicit_and_marked_as_paid():
    registry = load_registry(ROOT)
    for key, limit in (('nano_banana_3', 0), ('nano_banana_3_edit', 14)):
        entry = registry[key]
        assert (entry['engine'], entry['status'], entry['selection']) == ('gemini_api', 'EXPERIMENTAL', 'explicit_only')
        assert entry['billing'] == 'PAID_PER_CALL' and entry['max_reference_images'] == limit
        assert entry['backend']['auth'] == {'mode': 'env_api_key', 'env': ['GEMINI_API_KEY']}


@pytest.mark.parametrize('change, message', [
    (lambda e: e.pop('selection'), 'explicit_only'),
    (lambda e: e.update(status='ACTIVE'), 'without real-generation evidence'),
    (lambda e: e['backend'].update(api_key='x'), 'API backend allows only'),
    (lambda e: e['backend'].update(base_url='https://example.test'), 'API backend allows only'),
    (lambda e: e['backend'].update(model='../other'), 'model id'),
    (lambda e: e['backend'].update(max_reference_images=15), 'max_reference_images'),
    (lambda e: e['backend']['auth'].update(env=['AIza-a-real-key']), 'variable names only'),
])
def test_registry_rejects_unsafe_api_entries(box, change, message):
    box.edit_registry('nano_banana_3_edit', change)
    with pytest.raises(ValueError, match=message):
        load_registry(box.root)


def test_paid_workflows_need_explicit_id_and_opt_in(tmp_path):
    automatic = make(asset_id='fox', output_class='NONPIXEL_IMAGE', prompt='fox scout')
    decision = route_brief(automatic, ROOT)
    assert not str(decision.get('selected_workflow')).startswith('nano_banana')
    without_opt_in = text_brief()
    without_opt_in['workflow_preferences'].pop('allow_experimental')
    assert route_brief(without_opt_in, ROOT)['status'] == 'BLOCKED'
    assert route_brief(text_brief(), ROOT)['selected_workflow'] == 'nano_banana_3'
    assert route_brief(edit_brief(tmp_path, references=13)[0], ROOT)['selected_workflow'] == 'nano_banana_3_edit'
    assert route_brief(edit_brief(tmp_path, references=14)[0], ROOT)['status'] == 'BLOCKED'


def test_project_contracts_accept_the_editor(tmp_path):
    wall = tmp_path / 'wall.png'
    Image.new('RGB', (1920, 1080), (240, 236, 226)).save(wall)
    job = {'asset_id': 'wall_clean', 'project_id': 'isekai_examiner', 'provider': {'workflow_id': 'nano_banana_3_edit'},
           'variation': {'kind': 'CLEANUP', 'target': 'all baked-in text'}}
    decision = route_brief(variant_brief(environment_wall(), job, str(wall))[0], ROOT)
    assert decision['status'] == 'ROUTED' and decision['selected_workflow'] == 'nano_banana_3_edit'
    assert decision['delivery_handling']['operation'] == 'LOCAL_RESIZE_SAME_ASPECT'


def test_capabilities_show_price_and_paid_requirement(monkeypatch):
    class Offline:
        def __init__(self, *a, **k): pass
        def check_connection(self): raise OSError('offline')
    monkeypatch.setattr(api, 'ComfyClient', Offline)
    monkeypatch.setattr('assetpipe.providers.diagnose_providers', lambda config, engines=None: {
        'gemini_api': {'status': 'BLOCKED'}})
    result = api.capabilities(ROOT)
    assert result['external_cli_workflows']['nano_banana_3_edit']['pricing']['per_image_usd']['1K'] == 0.0336
    row = next(r for r in result['capabilities_v1']['rows'] if r['workflow_id'] == 'nano_banana_3_edit')
    assert 'PAID_PER_CALL' in row['requirements'] and row['environment'] == 'BLOCKED'


# ---------- key lookup ----------
def test_key_lookup_order_and_env_file_parsing(tmp_path, monkeypatch):
    env_file = tmp_path / '.env'
    env_file.write_text('# GEMINI_API_KEY=commented\nOTHER=1\nexport GEMINI_API_KEY="from-file"\n', encoding='utf-8')
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    monkeypatch.setattr(credentials, 'user_environment', lambda name: None)
    assert credentials.find_key(['GEMINI_API_KEY'], env_file) == ('from-file', {'name': 'GEMINI_API_KEY', 'source': 'ENV_FILE'})
    assert credentials.find_key(['GEMINI_API_KEY'], tmp_path / 'missing') is None
    monkeypatch.setattr(credentials, 'user_environment', lambda name: 'from-user')
    assert credentials.find_key(['GEMINI_API_KEY'], env_file)[1]['source'] == 'WINDOWS_USER_ENV'
    monkeypatch.setenv('GEMINI_API_KEY', 'from-process')
    assert credentials.find_key(['GEMINI_API_KEY'], env_file) == ('from-process', {'name': 'GEMINI_API_KEY', 'source': 'PROCESS_ENV'})


# ---------- diagnosis ----------
def test_missing_key_blocks_without_any_request(box, gemini, monkeypatch):
    monkeypatch.setattr(gemini_api, 'find_key', lambda names, env_file: None)
    manifest, error, _ = box.attempt(text_brief())
    assert manifest['error_code'] == 'AUTH_NOT_CONFIGURED' and gemini.requests == []


@pytest.mark.parametrize('probe, status, code', [
    ((400, {'error': {'message': 'API key not valid', 'details': [{'reason': 'API_KEY_INVALID'}]}}, {}), 'BLOCKED', 'AUTH_NOT_CONFIGURED'),
    ((403, {}, {}), 'BLOCKED', 'AUTH_NOT_CONFIGURED'), ((404, {}, {}), 'UNAVAILABLE', 'MODEL_NOT_FOUND'),
    ((500, b'oops', {}), 'UNAVAILABLE', 'API_ERROR')])
def test_probe_failures_stop_before_the_paid_request(box, gemini, probe, status, code):
    gemini.probe = probe
    manifest, _, _ = box.attempt(text_brief())
    provider = manifest['generation']['provider']
    assert (provider['status'], provider['error_code']) == (status, code)
    assert gemini.posts() == [] and provider['retry']['attempts'] == 0


def test_key_is_not_sent_to_a_redirect_target(box, gemini):
    other = FakeGemini()
    try:
        gemini.probe = (302, b'', {'Location': other.url + 'x'})
        diagnosis = create_provider('gemini_api', box.config()).diagnose()
        assert diagnosis.status == 'UNAVAILABLE' and other.requests == []
    finally:
        other.close()


# ---------- generation ----------
def test_text_generation_records_request_cost_and_original(box, gemini):
    data = image_bytes()
    gemini.reply = (200, answer({'text': 'planning', 'thought': True}, image_part(image_bytes((64, 64)), thought=True), image_part(data)), {})
    manifest, error, out = box.attempt(text_brief(), seed=7)
    assert error is None and manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    (_, path, headers, body), = gemini.posts()
    assert path.endswith('/gemini-nano-banana-3:generateContent') and KEY not in path
    assert {k.lower(): v for k, v in headers.items()}['x-goog-api-key'] == KEY
    assert body['generationConfig'] == {'responseModalities': ['IMAGE'], 'imageConfig': {'imageSize': '1K', 'background': 'OPAQUE'}}
    assert 'fox scout' in body['contents'][0]['parts'][0]['text']
    provider = manifest['generation']['provider']
    assert provider['outputs'][0]['sha256'] == hashlib.sha256(data).hexdigest() and provider['outputs'][0]['path'].endswith('.jpg')
    assert provider['cost_estimate']['usd'] == 0.0336 and provider['usage']['totalTokenCount'] == 1130
    assert provider['request']['request_id'] == 'resp-1' and provider['retry'] == {'attempts': 1, 'policy': 'NONE', 'fallback': 'NONE'}
    assert provider['reproducibility']['seed_requested'] == 7 and not provider['reproducibility']['seed_applied']
    assert KEY not in all_text(out)


def test_edit_sends_every_reference_in_order_and_delivers_exact_size(box, gemini, tmp_path):
    value, paths = edit_brief(tmp_path, references=2, resolution=[1280, 720])
    manifest, error, out = box.attempt(value)
    assert error is None and manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED'
    body = gemini.posts()[0][3]
    parts = body['contents'][0]['parts']
    assert [base64.b64decode(p['inlineData']['data']) for p in parts[:-1]] == [p.read_bytes() for p in paths]
    assert parts[0]['inlineData']['mimeType'] == 'image/png' and 'Images 2 to 3 are references only' in parts[-1]['text']
    assert body['generationConfig']['imageConfig']['aspectRatio'] == '16:9'
    provider = manifest['generation']['provider']
    assert [r['sha256'] for r in provider['references']] == [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    assert [r['role'] for r in provider['references']] == ['source', 'reference', 'reference']
    with Image.open(manifest['outputs'][0]) as image:
        assert image.size == (1280, 720)
    saved = json.loads(Path(provider['request_file']).read_text(encoding='utf-8'))
    assert 'omitted' in saved['contents'][0]['parts'][0]['inlineData']['data']


@pytest.mark.parametrize('reply, status, code', [
    ((200, answer(finish='IMAGE_SAFETY'), {}), 'FAILED', 'REFUSED'),
    ((200, {'promptFeedback': {'blockReason': 'PROHIBITED_CONTENT'}}, {}), 'FAILED', 'REFUSED'),
    ((200, answer({'text': 'no picture'}, finish='NO_IMAGE'), {}), 'FAILED', 'OUTPUT_MISSING'),
    ((200, answer(image_part(b'not an image')), {}), 'FAILED', 'OUTPUT_INVALID'),
    ((200, answer(image_part(image_bytes()), image_part(image_bytes())), {}), 'FAILED', 'OUTPUT_AMBIGUOUS'),
    ((429, {'error': {'message': 'quota for ' + KEY}}, {}), 'FAILED', 'QUOTA_EXCEEDED'),
    ((403, {'error': {'message': 'denied'}}, {}), 'BLOCKED', 'AUTH_NOT_CONFIGURED'),
    ((503, b'<html>', {}), 'FAILED', 'API_ERROR')])
def test_failures_are_classified_once_and_never_repeated(box, gemini, reply, status, code):
    gemini.reply = reply
    manifest, error, out = box.attempt(text_brief())
    provider = manifest['generation']['provider']
    assert error is not None and (provider['status'], provider['error_code']) == (status, code)
    assert len(gemini.posts()) == 1 and provider['retry']['attempts'] == 1
    assert KEY not in all_text(out)
    if code in {'OUTPUT_AMBIGUOUS', 'OUTPUT_INVALID'}:
        assert all(Path(row['path']).is_file() for row in provider['orphan_outputs'])


def test_timeout_is_one_attempt_and_says_it_may_be_charged(box, gemini, monkeypatch):
    gemini.hold = True
    original = gemini_api._call
    monkeypatch.setattr(gemini_api, '_call', lambda url, key, timeout, body=None: original(url, key, 0.5 if body else timeout, body))
    manifest, _, _ = box.attempt(text_brief())
    provider = manifest['generation']['provider']
    assert provider['error_code'] == 'TIMEOUT' and 'may have been charged' in provider['error'] and len(gemini.posts()) == 1


# ---------- size choices ----------
def test_size_tier_covers_the_request_without_overpaying():
    assert [choose_image_size(r) for r in (None, [1024, 1024], [1280, 720], [1212, 1300], [1920, 1080], [3840, 2160])] == \
        ['1K', '1K', '1K', '2K', '2K', '4K']
    with pytest.raises(ProviderFailed) as caught:
        choose_image_size([8000, 8000])
    assert caught.value.code == 'RESOLUTION_UNSUPPORTED'


def test_aspect_ratio_follows_the_source_unless_it_is_a_listed_ratio():
    assert choose_aspect_ratio(None, (1920, 1080), editing=True) == '16:9'
    assert choose_aspect_ratio(None, (1212, 1300), editing=True) is None  # the model keeps the input ratio
    assert choose_aspect_ratio(None, (1212, 1300), editing=False) == '1:1'
    assert choose_aspect_ratio('4:5', (1920, 1080), editing=True) == '4:5'
    with pytest.raises(ProviderFailed) as caught:
        choose_aspect_ratio('7:3', None, editing=False)
    assert caught.value.code == 'ASPECT_RATIO_UNSUPPORTED'
