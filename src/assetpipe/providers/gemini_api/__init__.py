"""Gemini API(generateContent)로 이미지를 만들고 편집하는 provider. 호출마다 요금이 든다.

CLI provider와 같은 순서를 지킨다: 진단 → 요청 전 차단 → 1회 요청(재시도·대체 없음) → 원본 보존 → 장애 분류.
API 키는 헤더로만 보내고 기록하지 않는다. 다른 주소로 키가 가지 않도록 리디렉션을 따라가지 않는다.
"""
from __future__ import annotations

import base64
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ..base import (AVAILABLE, BLOCKED, UNAVAILABLE, Diagnosis, ImageProvider, ProviderBlocked, ProviderError,
                    ProviderFailed, ProviderRun, check_exact_reference)
from ..cli_runner import Redactor, assert_not_nested, now_iso, sha256_file, sha256_text
from .credentials import find_key

DEFAULT_MODEL = 'gemini-nano-banana-3'
API_ROOT = 'https://generativelanguage.googleapis.com/v1beta/models/'
# https://ai.google.dev/gemini-api/docs/image-generation, 2026-12-22 확인.
ASPECT_RATIOS = ('1:1', '1:4', '1:8', '2:3', '3:2', '3:4', '4:1', '4:3', '4:5', '5:4', '8:1', '9:16', '16:9', '21:9')
IMAGE_SIZES = (('1K', 1), ('2K', 2), ('4K', 4))
# 편집 원본이 지원 비율과 이만큼 이내로 같을 때만 비율을 지정한다. 아니면 모델이 입력 비율을 따르게 둔다.
RATIO_TOLERANCE = 0.01
PROBE_TIMEOUT_SECONDS = 10
MIME_TYPES = {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'WEBP': 'image/webp'}
EXTENSIONS = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp'}
REFUSALS = {'SAFETY', 'PROHIBITED_CONTENT', 'BLOCKLIST', 'RECITATION', 'SPII',
            'IMAGE_SAFETY', 'IMAGE_PROHIBITED_CONTENT', 'IMAGE_RECITATION'}
AUTH_REASON = re.compile(r'API_KEY_INVALID|API key not valid|API key expired|PERMISSION_DENIED|UNAUTHENTICATED')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _call(url: str, key: str, timeout: float, body: bytes | None = None) -> tuple[int, bytes]:
    """HTTP 요청 1회. 상태 코드와 본문을 돌려주며 4xx/5xx도 예외로 만들지 않는다."""
    request = urllib.request.Request(url, data=body, method='GET' if body is None else 'POST',
                                     headers={'x-goog-api-key': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, exc.read()


def _json(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _is_auth_failure(status: int, raw: bytes) -> bool:
    return status in (401, 403) or status == 400 and bool(AUTH_REASON.search(raw.decode('utf-8', 'replace')))


def _ratio(text: str) -> float:
    width, height = text.split(':')
    return int(width) / int(height)


def choose_aspect_ratio(requested: str | None, size, *, editing: bool) -> str | None:
    """요청 비율이 있으면 그대로, 없으면 크기에서 고른다. None이면 필드를 보내지 않는다."""
    if requested:
        if requested not in ASPECT_RATIOS:
            raise ProviderFailed('ASPECT_RATIO_UNSUPPORTED', f'Gemini image output does not support aspect ratio {requested}')
        return requested
    if not size:
        return None
    target = size[0] / size[1]
    nearest = min(ASPECT_RATIOS, key=lambda item: max(_ratio(item) / target, target / _ratio(item)))
    if editing and abs(_ratio(nearest) / target - 1) > RATIO_TOLERANCE:
        return None
    return nearest


def choose_image_size(resolution) -> str:
    """요청 픽셀 수를 덮는 가장 작은 크기. 크기가 곧 요금이므로 필요 이상으로 올리지 않는다."""
    if not resolution:
        return IMAGE_SIZES[0][0]
    pixels = resolution[0] * resolution[1]
    for name, scale in IMAGE_SIZES:
        if pixels <= (scale * 1024) ** 2:
            return name
    raise ProviderFailed('RESOLUTION_UNSUPPORTED', f'{resolution[0]}x{resolution[1]} is larger than the 4K output this provider requests')


def _image_info(path: Path) -> tuple[str, tuple[int, int]]:
    from PIL import Image
    with Image.open(path) as image:
        return image.format, image.size


def _without_image_bytes(value: Any) -> Any:
    """기록용 사본: base64 이미지와 서명은 길이로 바꾼다. 이미지 원본은 파일과 해시로 따로 남는다."""
    if isinstance(value, dict):
        return {key: f'<{len(item)} chars omitted>' if key in ('data', 'thoughtSignature') and isinstance(item, str)
                else _without_image_bytes(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_without_image_bytes(item) for item in value]
    return value


class GeminiApiProvider(ImageProvider):
    engine = 'gemini_api'
    provider_id = 'gemini_api'

    def __init__(self, config):
        self.config = config
        self.settings = config.section('providers').get(self.engine, {}) or {}

    def _key(self, entry: dict | None):
        names = ((entry or {}).get('backend', {}).get('auth') or {}).get('env') or ['GEMINI_API_KEY']
        env_file = self.settings.get('env_file')
        return find_key(names, Path(self.config.root) / env_file if env_file else None)

    def diagnose(self, entry: dict | None = None) -> Diagnosis:
        """키와 모델을 모델 정보 조회(GET)로 확인한다. 이미지를 만들지 않는다."""
        diagnosis = Diagnosis(self.engine, self.engine, AVAILABLE)
        diagnosis.details.update({'generation_probe': 'NOT_RUN', 'auth_mode': 'env_api_key', 'billing': 'PAID_PER_CALL',
                                  'note': 'Real generation is confirmed only by the E2E check'})

        def stop(status, code, reason):
            diagnosis.status = status
            diagnosis.reasons.append(reason)
            diagnosis.details['block_code'] = code
            return diagnosis
        found = self._key(entry)
        if not found:
            return stop(BLOCKED, 'AUTH_NOT_CONFIGURED', 'GEMINI_API_KEY is not set (user environment variable or the .env file '
                        'named by providers.gemini_api.env_file)')
        key, diagnosis.details['key'] = found
        model = (entry or {}).get('backend', {}).get('model') or DEFAULT_MODEL
        try:
            status, raw = _call(API_ROOT + model, key, PROBE_TIMEOUT_SECONDS)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            return stop(UNAVAILABLE, 'API_UNREACHABLE', 'Gemini API could not be reached: ' + Redactor([key])(str(exc))[:200])
        if status == 200:
            diagnosis.details['model'] = model
            return diagnosis
        if _is_auth_failure(status, raw):
            return stop(BLOCKED, 'AUTH_NOT_CONFIGURED', f'Gemini API rejected the key (HTTP {status})')
        if status == 404:
            return stop(UNAVAILABLE, 'MODEL_NOT_FOUND', f'Gemini API does not offer {model} to this key')
        return stop(UNAVAILABLE, 'API_ERROR', f'Gemini API model check returned HTTP {status}')

    def run(self, brief: dict, entry: dict, output: Path, seed: int | None) -> ProviderRun:
        assert_not_nested()
        record: dict[str, Any] = {'provider_id': entry.get('id', self.engine), 'engine': self.engine, 'status': 'NOT_STARTED',
            'auth': {'mode': 'env_api_key', 'secrets_recorded': False},
            'reproducibility': {'seed': 'UNSUPPORTED', 'seed_requested': seed, 'seed_applied': False, 'exact_reproduction': 'UNSUPPORTED'},
            'retry': {'attempts': 0, 'policy': 'NONE', 'fallback': 'NONE'}}
        try:
            return self._run(brief, entry, Path(output), record)
        except ProviderError as exc:
            record.update({'status': exc.status, 'error_code': exc.code, 'error': Redactor()(str(exc))[:500]})
            exc.record = {**exc.record, **record}
            raise
        except Exception as exc:
            if not record['retry']['attempts']:
                raise
            # 요청이 이미 나간 뒤의 예상 밖 오류도 기록을 manifest에 남긴다. 재시도하지 않는다.
            message = Redactor()(f'{type(exc).__name__}: {exc}')[:500]
            record.update({'status': 'FAILED', 'error_code': 'PROVIDER_INTERNAL_ERROR', 'error': message})
            raise ProviderFailed('PROVIDER_INTERNAL_ERROR', message, record=record) from exc

    def _references(self, brief: dict, compiled: dict, record: dict) -> list[tuple[Path, str]]:
        if brief['source']['type'] != 'REFERENCE_IMAGE':
            return []
        paths = [Path(p) for p in [*brief['source']['paths'], *brief['source'].get('references', [])]]
        exact = compiled.get('delivery_profile', {}).get('reference_input')
        rows, images = [], []
        for order, path in enumerate(paths):
            if not path.is_file():
                raise ProviderFailed('REFERENCE_MISSING', 'Reference image does not exist')
            row = {'order': order, 'role': 'source' if order == 0 else 'reference', 'sha256': sha256_file(path)}
            if order == 0 and exact in {'EXACT_RGBA', 'EXACT_RGB'}:
                check_exact_reference(path, exact, brief['constraints']['resolution'])
                row['contract'] = exact + '_UNCHANGED'
            rows.append(row)
            images.append((path, MIME_TYPES[_image_info(path)[0]]))
        record['references'] = rows
        return images

    def wrap_prompt(self, spec_text: str, count: int) -> str:
        lead = ''
        if count:
            lead = ('Edit the attached image. Preserve the identity and every feature the instructions do not change.\n' if count == 1 else
                    f'Image 1 is the image to edit. Images 2 to {count} are references only; do not copy their framing or background.\n'
                    'Preserve the identity in image 1 and every feature the instructions do not change.\n')
        return lead + 'Create exactly one image.\n\n' + spec_text

    def _run(self, brief: dict, entry: dict, output: Path, record: dict) -> ProviderRun:
        from ...manifests import write
        from ...prompts import compile_prompt
        backend = entry['backend']
        diagnosis = self.diagnose(entry)
        record['diagnosis'] = diagnosis.as_dict()
        diagnosis.raise_if_not_available()
        key, record['auth']['key'] = self._key(entry)
        redact = Redactor([key])
        compiled = compile_prompt(brief, entry, self.config.root)
        write(output / 'compiled_prompt.json', compiled)
        references = self._references(brief, compiled, record)
        resolution = brief['constraints']['resolution']
        source_size = _image_info(references[0][0])[1] if references else None
        aspect = choose_aspect_ratio(compiled.get('aspect_ratio'), source_size or resolution, editing=bool(references))
        size = choose_image_size(resolution)
        prompt = self.wrap_prompt(compiled['positive'], len(references))
        # 투명 배경은 로컬 납품 단계가 만든다. 모델이 임의로 투명 출력을 고르지 않게 불투명으로 고정한다.
        image_config = {'imageSize': size, 'background': 'OPAQUE', **({'aspectRatio': aspect} if aspect else {})}
        parts = []
        for (path, mime), row in zip(references, record.get('references', [])):
            data = path.read_bytes()
            if sha256_file(path) != row['sha256']:
                raise ProviderFailed('REFERENCE_CHANGED', 'Reference image changed while the request was prepared')
            parts.append({'inlineData': {'mimeType': mime, 'data': base64.b64encode(data).decode('ascii')}})
        request = {'contents': [{'role': 'user', 'parts': [*parts, {'text': prompt}]}],
                   'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': image_config}}
        log_dir = output / self.engine
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / 'prompt.txt').write_text(prompt, encoding='utf-8')
        write(log_dir / 'request.json', _without_image_bytes(request))
        price = (entry.get('pricing') or {}).get('per_image_usd', {}).get(size)
        record.update({'tool': 'generateContent', 'model': {'configured': backend['model'], 'reported': None},
            'prompt_sha256': sha256_text(prompt), 'prompt_file': str(log_dir / 'prompt.txt'),
            'negative_prompt_mode': compiled.get('negative_mode'), 'request_file': str(log_dir / 'request.json'),
            'image_config': image_config,
            'cost_estimate': {'usd': price, 'basis': 'one output image; input and thinking tokens not included',
                              'price_checked': (entry.get('pricing') or {}).get('checked')},
            'status': 'RUNNING', 'started': now_iso()})
        timeout = backend['timeout_seconds']
        body = json.dumps(request).encode('utf-8')
        record['retry']['attempts'] = 1
        clock = time.monotonic()
        try:
            status, raw = _call(f"{API_ROOT}{backend['model']}:generateContent", key, timeout, body)
        except (OSError, http.client.HTTPException) as exc:
            timed_out = isinstance(exc, TimeoutError) or isinstance(getattr(exc, 'reason', None), TimeoutError)
            raise ProviderFailed('TIMEOUT' if timed_out else 'API_UNREACHABLE',
                (f'Gemini API gave no answer within {timeout} s' if timed_out else 'Gemini API connection failed: ' + redact(str(exc))[:200])
                + '; the request may have been charged and is not repeated') from exc
        finally:
            record.update({'finished': now_iso(), 'duration_seconds': round(time.monotonic() - clock, 3)})
        response = _json(raw)
        record['http_status'] = status
        (log_dir / 'response.json').write_text(
            redact(json.dumps(_without_image_bytes(response), ensure_ascii=False, indent=2)), encoding='utf-8')
        record['response_file'] = str(log_dir / 'response.json')
        if status != 200:
            error = response.get('error') if isinstance(response.get('error'), dict) else {}
            message = f"Gemini API returned HTTP {status}: {redact(str(error.get('message') or 'no error message'))[:300]}"
            if _is_auth_failure(status, raw):
                raise ProviderBlocked('AUTH_NOT_CONFIGURED', message)
            raise ProviderFailed('QUOTA_EXCEEDED' if status == 429 else 'API_ERROR', message)
        return self._collect(response, backend, log_dir, record)

    def _collect(self, response: dict, backend: dict, log_dir: Path, record: dict) -> ProviderRun:
        usage = response.get('usageMetadata')
        record.update({'request': {'request_id': response.get('responseId'), 'session_id': None}, 'usage': usage,
                       'usage_support': 'REPORTED' if usage else 'NOT_REPORTED'})
        record['model']['reported'] = response.get('modelVersion')
        candidates = response.get('candidates') or []
        reasons = [c.get('finishReason') for c in candidates if c.get('finishReason')]
        blocked = (response.get('promptFeedback') or {}).get('blockReason')
        record['finish_reasons'] = reasons
        images = [part['inlineData']['data'] for candidate in candidates
                  for part in (candidate.get('content') or {}).get('parts') or []
                  if not part.get('thought') and (part.get('inlineData') or {}).get('data')]
        if not images:
            refusal = blocked or next((r for r in reasons if r in REFUSALS), None)
            if refusal:
                raise ProviderFailed('REFUSED', f'Gemini declined to generate the image ({refusal})')
            raise ProviderFailed('OUTPUT_MISSING', f"Gemini answered without an image (finishReason: {', '.join(reasons) or 'none'})")
        chosen = len(images) <= backend['max_outputs']
        folder = log_dir / ('raw' if chosen else 'orphans')
        folder.mkdir(parents=True, exist_ok=True)
        rows = []
        for index, data in enumerate(images, 1):
            received = folder / f'{index:02d}_gemini.bin'
            received.write_bytes(base64.b64decode(data))
            try:
                extension = EXTENSIONS[_image_info(received)[0]]
            except (KeyError, OSError) as exc:
                record['orphan_outputs'] = [*rows, {'path': str(received), 'sha256': sha256_file(received)}]
                raise ProviderFailed('OUTPUT_INVALID', 'Gemini returned data that is not a PNG, JPEG or WebP image') from exc
            target = received.replace(received.with_suffix(extension))
            rows.append({'path': str(target), 'sha256': sha256_file(target), 'bytes': target.stat().st_size})
        if not chosen:
            record['orphan_outputs'] = rows
            raise ProviderFailed('OUTPUT_AMBIGUOUS', f'{len(images)} images were returned; refusing to guess which one to use')
        record.update({'outputs': rows, 'status': 'COMPLETED'})
        return ProviderRun([Path(row['path']) for row in rows], record)
