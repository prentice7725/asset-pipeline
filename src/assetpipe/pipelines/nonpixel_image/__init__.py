from ...providers import EXTERNAL_ENGINES, ProviderError, create_provider
from ...providers.comfyui import ComfyUIProvider
from ...qa import basic_image_qa

REFERENCE_FORMATS = ('PNG', 'JPEG', 'WEBP')


def reference_inputs(brief, workflow=None):
    """Check every reference image before any provider is called; asset_route runs the same check.

    ``source.paths`` holds exactly one edit source and ``source.references`` the extra visual
    references, in order. The count includes the source and may not exceed the workflow's
    ``max_reference_images`` (1 without a workflow). Each file must be a readable PNG/JPEG/WebP.
    Returns one row per image (order, role, path, sha256), or None for a non-reference brief.
    A ``reference_role: STYLE`` workflow has no edit source: every image is recorded as ``style``.
    """
    if brief['source']['type'] != 'REFERENCE_IMAGE':
        return None
    import hashlib
    from pathlib import Path
    from PIL import Image, UnidentifiedImageError
    paths, extra = brief['source']['paths'], brief['source']['references']
    # The registry sets max_reference_images on every entry; an entry built without it keeps the old one-image rule.
    limit = 1 if workflow is None else workflow.get('max_reference_images', 1)
    if len(paths) != 1:
        raise ValueError('REFERENCE_COUNT_UNSUPPORTED: exactly one edit source image is required in source.paths')
    if 1 + len(extra) > limit:
        raise ValueError(f'REFERENCE_COUNT_UNSUPPORTED: {1 + len(extra)} images supplied; '
                         f'the workflow accepts at most {limit} including the edit source')
    style = (workflow or {}).get('reference_role') == 'STYLE'
    rows = []
    for order, value in enumerate([*paths, *extra]):
        reference = Path(value)
        if not reference.is_file():
            raise ValueError(f'REFERENCE_MISSING: reference image {order} does not exist')
        try:
            with Image.open(reference) as image:
                kind = image.format
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
            raise ValueError(f'REFERENCE_FORMAT_UNSUPPORTED: reference image {order} is not a readable image') from None
        if kind not in REFERENCE_FORMATS:
            raise ValueError(f'REFERENCE_FORMAT_UNSUPPORTED: {kind} reference images are not supported')
        rows.append({'order': order, 'role': 'style' if style else 'source' if order == 0 else 'reference', 'path': str(reference.resolve()),
                     'sha256': hashlib.sha256(reference.read_bytes()).hexdigest()})
    return rows


def preflight_reference(brief, workflow=None):
    """Single-source compatibility wrapper: returns the edit source path, or None."""
    rows = reference_inputs(brief, workflow)
    from pathlib import Path
    return Path(rows[0]['path']) if rows else None


def run(brief, workflow, config, directory, manifest, seed):
    from ...portrait_delivery import profile, preflight
    references = reference_inputs(brief, workflow)
    if references:
        # Order, role and hash of every image the provider receives, recorded before it is called.
        manifest['generation']['reference_inputs'] = references
    delivery = profile(brief, config.root, workflow['id'], workflow)
    if delivery:
        preflight(delivery)
    engine = workflow.get('engine', 'comfyui')
    external = engine in EXTERNAL_ENGINES
    if not external:
        paths = ComfyUIProvider(config).generate(brief, workflow, directory / '010_generation', seed)
    else:
        try:
            result = create_provider(engine, config).run(brief, workflow, directory / '010_generation', seed)
        except ProviderError as exc:
            # 실패해도 provider 기록(진단·로그·타이밍)은 manifest에 남긴다. 다른 provider로 넘어가지 않는다.
            manifest['generation']['provider'] = exc.record
            raise
        paths = result.outputs
        manifest['generation']['provider'] = result.record
    if not paths:
        raise ValueError('Generation produced no outputs')
    compiled_path = directory / '010_generation' / 'compiled_prompt.json'
    if compiled_path.is_file():
        import json
        compiled = json.loads(compiled_path.read_text(encoding='utf-8'))
        manifest['generation']['compiled_prompt'] = compiled
        if compiled.get('exclusion_review'):
            manifest['exclusion_review'] = compiled['exclusion_review']
    elif delivery:
        raise ValueError('Portrait delivery requires preserved compiled prompt evidence')
    return deliver(paths, brief, delivery, directory, manifest, external_engine=external)


def deliver(paths, brief, delivery, directory, manifest, *, external_engine=False):
    """Local delivery and QA of finished source images. Shared by a new generation and a reprocess run."""
    from ...portrait_delivery import process
    if delivery:
        manifest['generation']['raw_outputs'] = [str(path) for path in paths]
        limit = brief['constraints'].get('max_file_kb')
        extra = {'max_file_kb': limit} if limit else {}
        processed = [process(path, brief['constraints']['resolution'], delivery,
                             directory / '020_delivery' / str(index), **extra) for index, path in enumerate(paths)]
        paths = [row[0] for row in processed]
        manifest['portrait_delivery'] = [row[1] for row in processed]
        manifest['delivery_ready'] = False
    reports = [basic_image_qa(path, brief, external_engine=external_engine) for path in paths]
    for report, record in zip(reports, manifest.get('portrait_delivery', [])):
        if record.get('alpha_checks'):
            # Warnings are reported beside the result; they never turn a candidate into a failure.
            report.update(record['alpha_checks'])
    manifest['qa_results'].extend(reports)
    failed = [reason for report in reports for reason in report['reasons']]
    if failed:
        manifest['pipeline_steps'].append({'step': 'generation_and_basic_qa', 'status': 'FAIL'})
        # 불충족 결과는 자동 통과시키지 않는다. 원본 후보는 검토를 위해 manifest에 남긴다.
        manifest['generation']['rejected_outputs'] = [str(path) for path in paths]
        raise ValueError(failed[0])
    manifest['pipeline_steps'].append({'step': 'generation_and_basic_qa', 'status': 'PASS'})
    manifest['outputs'] = [str(path) for path in paths]
    manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'
    return manifest
