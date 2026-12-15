from ..base import AVAILABLE, UNAVAILABLE, Diagnosis, ImageProvider, ProviderRun
from ..._ported.comfy_bridge.runner import run_workflow
from ..._ported.comfy_bridge.client import ComfyClient

class ComfyUIProvider(ImageProvider):
    engine = 'comfyui'
    provider_id = 'comfyui'

    def __init__(self, config):
        self.config = config

    def generate(self, brief, workflow, output, seed):
        from ...prompts import compile_prompt, workflow_values
        from ...manifests import write
        compiled = compile_prompt(brief, workflow, self.config.root)
        values = workflow_values(compiled, workflow, brief)
        from pathlib import Path
        reference = Path(brief['source']['paths'][0]) if brief['source']['type'] == 'REFERENCE_IMAGE' else None
        # Extra visual references follow the edit source in brief order; the graph's reference slots take them.
        extra = [Path(p) for p in brief['source']['references']] if reference is not None else []
        # Repository custom nodes the graph needs must be loaded at the repository version before submit.
        from .custom_nodes import require
        comfy = self.config.section('comfyui')
        client = ComfyClient(comfy.get('base_url', 'http://127.0.0.1:8188'), request_timeout=comfy.get('request_timeout_seconds', 30))
        require(client._json, self.config.root, workflow['workflow_name'])
        from ...manifests import execution
        record = execution.active(Path(output).parent)
        failed = True
        try:
            paths = run_workflow(self.config, workflow_name=workflow['workflow_name'], prompt=compiled['positive'], negative_prompt=compiled['negative'], seed=seed, input_image=reference, output_dir=output, workflow_inputs=values, filename_prefix=f'assetpipe/{brief["asset_id"]}', reference_images=extra)
            failed = False
            return paths
        finally:
            if record is not None:
                _note_acceptance(record, Path(output))
            try:
                write(output / 'compiled_prompt.json', compiled)
            except Exception:
                # 실행 실패가 이미 있으면 그것이 원인이다. 보조 기록 쓰기 실패로 덮지 않는다.
                if not failed:
                    raise
                if record is not None:
                    _note_acceptance(record, None, 'COMPILED_PROMPT_WRITE_FAILED')

    def history(self, prompt_id):
        """Look up one already confirmed prompt id. GET only: nothing is queued or cancelled.

        An empty history is not proof of failure; ComfyUI history can be cleared.
        """
        comfy = self.config.section('comfyui')
        client = ComfyClient(comfy.get('base_url', 'http://127.0.0.1:8188'), request_timeout=comfy.get('request_timeout_seconds', 30))
        try:
            answer = client._json(f'/history/{prompt_id}')
        except Exception:
            return 'UNREACHABLE'
        return 'FOUND' if isinstance(answer, dict) and isinstance(answer.get(prompt_id), dict) else 'EMPTY'

    # 공통 인터페이스. 기존 generate()의 동작과 시그니처는 그대로 두고 그 위에 얹는다.
    def diagnose(self, entry=None):
        url = self.config.section('comfyui').get('base_url', 'http://127.0.0.1:8188')
        try:
            stats = ComfyClient(url, request_timeout=2).check_connection()
        except Exception as exc:
            return connection_diagnosis(url, error=exc)
        return connection_diagnosis(url, stats)

    def run(self, brief, entry, output, seed):
        paths = self.generate(brief, entry, output, seed)
        return ProviderRun(list(paths), {'provider_id': entry.get('id', self.engine), 'engine': self.engine, 'status': 'COMPLETED',
            'reproducibility': {'seed': 'SUPPORTED', 'seed_requested': seed, 'seed_applied': True}})


def connection_diagnosis(url, stats=None, error=None):
    """One /system_stats probe as a provider diagnosis.

    asset_capabilities builds this from the same probe as environment_readiness, so one
    response cannot report ComfyUI both reachable and unreachable."""
    if error is not None:
        return Diagnosis('comfyui', 'comfyui', UNAVAILABLE, [f'ComfyUI is not reachable: {error}'], {'base_url': url, 'block_code': 'COMFYUI_UNREACHABLE'})
    return Diagnosis('comfyui', 'comfyui', AVAILABLE, [], {'base_url': url, 'version': stats.get('system', {}).get('comfyui_version'), 'generation_probe': 'NOT_RUN'})


def _note_acceptance(record, output, error=None):
    """Record the prompt id the runner saved after the queue accepted it; unknown stays null."""
    import json
    try:
        if error is not None:
            record.error(error)
            return
        generated = json.loads((output / 'generation.json').read_text(encoding='utf-8'))
        prompt_id = generated.get('prompt_id') if isinstance(generated, dict) else None
        if isinstance(prompt_id, str) and prompt_id:
            record.mark('ACCEPTED', prompt_id=prompt_id)
    except Exception:
        pass  # no acceptance evidence: the record keeps the conservative DISPATCH_IMMINENT state
