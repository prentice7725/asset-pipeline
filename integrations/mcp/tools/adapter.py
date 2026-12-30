"""Request/path validation and delegation only. No production algorithms."""
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4
import yaml
from jsonschema import Draft202012Validator
from assetpipe import api
from assetpipe.brief import load, validate
from assetpipe.manifests import now, write
from assetpipe.paths import RootResolver, ROOTS_ENV

class Adapter:
    def __init__(self, config):
        path = Path(config).resolve()
        values = yaml.safe_load(path.read_text(encoding='utf-8'))
        if (not isinstance(values, dict) or not {'core_root', 'source_roots', 'output_root'} <= set(values)
                or not set(values) <= {'core_root', 'source_roots', 'output_root', 'adoption_ledger'}):
            raise ValueError('Config requires core_root, source_roots, output_root and allows adoption_ledger')
        if not isinstance(values['source_roots'], list) or not values['source_roots']:
            raise ValueError('source_roots must be a nonempty list')
        self.root = (path.parent / values['core_root']).resolve(strict=True)
        self.sources = [(path.parent / p).resolve(strict=True) for p in values['source_roots']]
        if any(not p.is_dir() for p in self.sources):
            raise ValueError('Configured source roots must be directories')
        self.output = (path.parent / values['output_root']).resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        # The person's decisions, shared with the CLI. Default: next to the run output folder.
        self.ledger = (path.parent / values['adoption_ledger']).resolve() if values.get('adoption_ledger') \
            else self.output.parent / 'adoptions.jsonl'
        # Registered per-project style images, kept beside the ledger the CLI uses.
        self.style_book = self.ledger.parent / 'style_references.jsonl'
        self.resolver = RootResolver([*self.sources, self.output], base=self.root)
        self.output_resolver = RootResolver([self.output])
        self._children = {}
        status = json.loads((self.root / 'docs/bootstrap_status.json').read_text(encoding='utf-8'))
        if status.get('status') != 'ASSET_PIPELINE_V0_1_BOOTSTRAP_PASS':
            raise ValueError('Core bootstrap precondition has not passed')

    def source(self, value, *, file=True):
        if not isinstance(value, str) or not value or '\x00' in value:
            raise ValueError('Invalid source path')
        path = self.resolver(value)
        if file and not path.is_file():
            raise ValueError('Expected a regular source file')
        return path

    def output_path(self, value):
        return self.output_resolver(value, strict=False)

    def secure_brief(self, brief):
        brief = validate(copy.deepcopy(brief))
        for key in ['paths', 'references']:
            brief['source'][key] = [str(self.source(p)) for p in brief['source'][key]]
        if 'synth' in brief:
            # 합성 파라미터도 다른 입력처럼 허용 루트 안의 파일이어야 한다.
            brief['synth']['params_path'] = str(self.source(brief['synth']['params_path']))
        if brief.get('motion', {}).get('source_video'):
            brief['motion']['source_video'] = str(self.source(brief['motion']['source_video']))
        if brief['source']['type'] == 'DOCUMENTS':
            for note in brief['source_notes']:
                note['source'] = str(self.source(note['source']))
                if note['source'] not in brief['source']['paths']:
                    raise ValueError('Document note refers to an undeclared source')
        return brief

    def runtime(self):
        """Compare the revision this server runs with the one deployed on disk now.

        A redeploy only affects servers started after it, so a session left open keeps generating with
        the old code and configuration. Outside a deployed runtime there is nothing to compare."""
        pointer = self.root.parent / 'revision.txt'
        if not re.fullmatch('[a-f0-9]{40}', self.root.name) or not pointer.is_file():
            return {'status': 'NOT_DEPLOYED', 'runtime_revision': None, 'disk_revision': None}
        try:
            disk = pointer.read_text(encoding='utf-8').strip()
        except OSError:
            disk = None
        return {'status': 'UNKNOWN' if not disk else 'CURRENT' if disk == self.root.name else 'STALE',
                'runtime_revision': self.root.name, 'disk_revision': disk or None}

    def _with_runtime(self, response):
        """Add the runtime revision, and a warning when it is stale. Never blocks the call."""
        runtime = self.runtime()
        response['runtime'] = runtime
        if runtime['status'] == 'STALE':
            response['warnings'] = [*response.get('warnings', []), {'code': 'STALE_MCP_RUNTIME', 'message':
                f"This MCP server runs {runtime['runtime_revision'][:7]} but {runtime['disk_revision'][:7]} is deployed. "
                'Restart the host session before generating; until then the old code, models and settings are used.'}]
        return response

    def capabilities(self):
        return self._with_runtime(api.capabilities(self.root, run_roots=[self.output]))

    def build_brief(self, **kwargs):
        project_id = kwargs.pop('project_id', None)
        duration_seconds = kwargs.pop('duration_seconds', None)
        model_3d = kwargs.pop('model_3d', None)
        asset_type = kwargs.pop('asset_type', None)
        if asset_type is not None and not asset_type.strip():
            raise ValueError('asset_type must not be empty')
        if not kwargs['request_text'].strip():
            raise ValueError('request_text must not be empty')
        if kwargs.get('output_class') is None:
            if kwargs.get('prepared_brief') is None:
                return {'status': 'BLOCKED', 'brief': None, 'review_items': ['Choose an output class before creating the brief']}
            kwargs['output_class'] = kwargs['prepared_brief'].get('output_class')
        kwargs['source_documents'] = [str(self.source(p)) for p in kwargs.get('source_documents', [])]
        if kwargs.get('reference_image'):
            kwargs['reference_image'] = str(self.source(kwargs['reference_image']))
        if kwargs.get('prepared_brief') is not None:
            kwargs['prepared_brief'] = self.secure_brief(kwargs['prepared_brief'])
        brief = api.build_brief(**kwargs)
        if project_id is not None:
            brief['project_id'] = project_id
        if asset_type is not None:
            brief['asset_type'] = asset_type.strip()
        if duration_seconds is not None:
            if brief['output_class'] == 'BGM':
                brief['bgm'] = {**brief.get('bgm', {}), 'duration_seconds': duration_seconds}
            elif brief['output_class'] == 'SFX':
                brief['audio'] = {'duration_seconds': duration_seconds}
            else:
                raise ValueError('duration_seconds is only supported for SFX and BGM')
        if model_3d is not None:
            from assetpipe.model3d import VIEWS, apply
            views = {view: str(self.source(model_3d[f'{view}_image'])) for view in VIEWS if model_3d.get(f'{view}_image')}
            settings = {k: v for k, v in model_3d.items() if k not in {f'{view}_image' for view in VIEWS}}
            brief = apply(brief, views=views, **settings)
        return {'status': 'BRIEF_READY', 'brief': self.secure_brief(brief), 'review_items': brief['unspecified_elements']}

    def _route(self, brief):
        """Route as the launched CLI will, including the project's registered style images."""
        bound, decision = api.route_project_brief(brief, self.root, self.resolver, style_book=self.style_book)
        self.secure_brief(bound)  # Registered images must lie inside the allowed roots too.
        return decision

    def route(self, brief):
        return self._route(self.secure_brief(brief))

    def generate(self, *, brief=None, brief_file=None, seed=None):
        if (brief is None) == (brief_file is None):
            raise ValueError('Supply exactly one of brief or brief_file')
        if seed is not None and (type(seed) is not int or not 0 <= seed <= 2**64 - 1):
            raise ValueError('seed must be an unsigned 64-bit integer')
        value = self.secure_brief(load(self.source(brief_file)) if brief_file else brief)
        decision = self._route(value)
        if decision['status'] == 'BLOCKED':
            return self._with_runtime({**decision, 'run_id': None, 'outputs': [], 'review_items': decision['missing_requirements']})
        extra = ['--style-references', str(self.style_book)] + ([] if seed is None else ['--seed', str(seed)])
        response = self._launch(value, decision['selected_workflow'],
                                lambda brief_path: ['create', '--brief', str(brief_path)], extra)
        return {**response, **{key: decision[key] for key in ('project_style_reference', 'style_notes') if decision.get(key)}}

    def reprocess(self, run_id=None, clean_enclosed_hair_gaps=False, external_image=None, rig_model=None):
        """Convert a finished run's kept source image or one image made elsewhere, or rig one 3D model, as a new run."""
        from assetpipe.pipelines.nonpixel_image.reprocess import plan
        if type(clean_enclosed_hair_gaps) is not bool:
            raise ValueError('clean_enclosed_hair_gaps must be a boolean')
        if sum(value is not None for value in (run_id, external_image, rig_model)) != 1:
            raise ValueError('Supply exactly one of run_id, external_image or rig_model')
        if rig_model is not None:
            if clean_enclosed_hair_gaps:
                raise ValueError('clean_enclosed_hair_gaps does not apply to rig_model')
            return self._rig(rig_model)
        if external_image is not None:
            return self._import_image(external_image, clean_enclosed_hair_gaps)
        _, receipt = self._receipt(run_id)
        manifest = self.output_path(receipt['manifest'])
        if not manifest.is_file():
            raise ValueError('REPROCESS_NO_SOURCE: the run has no manifest')
        recorded = json.loads(manifest.read_text(encoding='utf-8'))
        if recorded.get('output_class') == 'BGM':
            if clean_enclosed_hair_gaps:
                raise ValueError('clean_enclosed_hair_gaps does not apply to a BGM run')
            return self._cut_loop(run_id, manifest, recorded)
        work = plan(manifest, self.root, clean_enclosed_hair_gaps=clean_enclosed_hair_gaps, resolver=self.resolver)
        extra = ['--clean-enclosed-hair-gaps'] if clean_enclosed_hair_gaps else []
        response = self._launch(work['brief'], work['parent']['workflow']['id'],
                                lambda _: ['reprocess', '--run', str(manifest)], extra, reprocess_of=run_id)
        return {**response, 'reprocess_of': run_id}

    def _cut_loop(self, run_id, manifest, recorded):
        """A loopable cut of a finished BGM run's track, as a new run."""
        from assetpipe.pipelines.bgm import loop
        facts = {'reprocess_of': run_id, 'source_track_sha256': loop.plan(manifest, self.resolver)['sha256']}
        brief = {'output_class': 'BGM', 'operation': 'LOOP_CUT', 'asset_id': recorded['asset_id'],
                 'project_id': recorded.get('project_id', 'default')}
        return {**self._launch(brief, loop.WORKFLOW, lambda _: ['bgm-loop', '--run', str(manifest)], [], **facts), **facts}

    def _import_image(self, request, clean_enclosed_hair_gaps):
        from assetpipe.pipelines.nonpixel_image.reprocess import EXTERNAL, plan_import
        required, optional = {'path', 'asset_id', 'resolution'}, {'project_id', 'asset_type', 'max_file_kb'}
        if not isinstance(request, dict) or not required <= set(request) or not set(request) <= required | optional:
            raise ValueError('external_image takes path, asset_id, resolution and optionally project_id, asset_type, max_file_kb')
        source = self.source(request['path'])
        facts = {key: value for key, value in request.items() if key != 'path' and value is not None}
        work = plan_import(source, self.root, clean_enclosed_hair_gaps=clean_enclosed_hair_gaps, resolver=self.resolver, **facts)
        brief, digest = work['brief'], work['source']['sha256']
        extra = ['--asset-id', brief['asset_id'], '--project', brief['project_id'], '--asset-type', brief['asset_type'],
                 '--size', *map(str, brief['constraints']['resolution'])]
        if brief['constraints']['max_file_kb']:
            extra += ['--max-file-kb', str(brief['constraints']['max_file_kb'])]
        if clean_enclosed_hair_gaps:
            extra.append('--clean-enclosed-hair-gaps')
        response = self._launch(brief, EXTERNAL, lambda _: ['reprocess', '--image', str(source)], extra, imported_sha256=digest)
        return {**response, 'imported_sha256': digest}

    def _rig(self, request):
        """EXPERIMENTAL: a skeleton for a finished MODEL_3D run's GLB or one GLB file. Refusals come before a run exists."""
        from assetpipe._ported.comfy_bridge.workflow_loader import load_workflow
        from assetpipe._ported.config import load_config
        from assetpipe.pipelines.model_3d import rig
        if not isinstance(request, dict):
            raise ValueError('rig_model must be an object such as {"run_id": "..."} or {"path": "C:/.../hero.glb"}')
        request = {key: value for key, value in request.items() if value is not None}
        unknown = sorted(set(request) - {'run_id', 'path', 'asset_id', 'project_id', 'seed'})
        if unknown:
            raise ValueError(f"rig_model does not take {', '.join(unknown)}; it takes run_id or path, and optionally seed, asset_id, project_id")
        if ('run_id' in request) == ('path' in request):
            raise ValueError('rig_model needs exactly one of run_id (a finished MODEL_3D run) or path (a GLB file)')
        if 'run_id' in request and {'asset_id', 'project_id'} & set(request):
            raise ValueError('rig_model with run_id keeps the ids of that run; leave out asset_id and project_id')
        facts = {}
        if 'run_id' in request:
            model, asset_id, project_id = self._finished_model(request['run_id'])
            facts['rig_of'] = request['run_id']
        else:
            model = self.source(request['path'])
            asset_id, project_id = request.get('asset_id', model.stem), request.get('project_id', 'default')
        if not isinstance(asset_id, str) or not isinstance(project_id, str):
            raise ValueError('rig_model asset_id and project_id must be text')
        config, seed = load_config(self.root / 'config/pipeline.yaml'), request.get('seed', 0)
        rig.preflight(model, config, load_workflow(rig.WORKFLOW, self.root / 'config/workflows'), seed, asset_id, project_id)
        facts.update(source_model_sha256=rig.sha(model), seed=seed)
        response = self._launch({'output_class': 'MODEL_3D', 'operation': 'RIG', 'asset_id': asset_id, 'project_id': project_id}, rig.WORKFLOW,
                                lambda _: ['model-3d-rig', '--model', str(model), '--seed', str(seed)],
                                ['--asset-id', asset_id, '--project', project_id], **facts)
        return {**response, **facts}

    def _finished_model(self, run_id):
        """The verified GLB of a finished MODEL_3D run, with the run's own ids."""
        from assetpipe.results import readers
        _, receipt = self._receipt(run_id)
        manifest = self.output_path(receipt['manifest'])
        if not manifest.is_file():
            raise ValueError('MODEL_3D_RIG: the run has no manifest')
        recorded = json.loads(manifest.read_text(encoding='utf-8'))
        if recorded.get('output_class') != 'MODEL_3D':
            raise ValueError('MODEL_3D_RIG: the run is not a MODEL_3D run')
        summary = readers.summarize(manifest, kind='MODEL_RUN', resolver=self.resolver)
        models = [row['path'] for row in summary['artifacts'] if row['role'] == 'MODEL_GLB']
        if summary['execution'] != 'COMPLETED' or len(models) != 1:
            raise ValueError('MODEL_3D_RIG: the run has no finished, unchanged model')
        return self.output_path(models[0]), recorded['asset_id'], recorded.get('project_id', 'default')

    def _launch(self, value, workflow_id, arguments, extra, **facts):
        """Start one CLI run in its own process and return its receipt without waiting."""
        run_id = uuid4().hex
        project_id = value.get('project_id', 'default')
        project_root = self.output_path(self.output / project_id)
        directory = self.output_path(project_root / 'runs' / value['asset_id'] / run_id)
        request_dir = self.output_path(project_root / 'requests')
        request_dir.mkdir(parents=True, exist_ok=True)
        brief_path = self.output_path(request_dir / f'{run_id}.brief.json')
        receipt_path = self.output_path(request_dir / f'{run_id}.json')
        write(brief_path, value)
        command = [sys.executable, '-m', 'assetpipe', '--root', str(self.root), *arguments(brief_path), '--output', str(directory), *extra]
        receipt = {'run_id': run_id, 'project_id': project_id, 'status': 'STARTING', 'asset_id': value['asset_id'], 'manifest': str(directory / 'run_manifest.json'),
            'brief': str(brief_path), 'created_at': now(), **facts}
        write(receipt_path, receipt)
        try:
            log_path = self.output_path(request_dir / f'{run_id}.log')
            with log_path.open('xb') as log:
                child = subprocess.Popen(command, cwd=self.root, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    shell=False, env={**os.environ, ROOTS_ENV: self.resolver.environment()}, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            self._children[run_id] = child
            receipt.update({'pid': child.pid, 'log': str(log_path)})
            write(receipt_path, receipt)
        except Exception as exc:
            receipt.update({'status': 'FAILED', 'error': str(exc)})
            write(receipt_path, receipt)
            raise
        return self._with_runtime({'run_id': run_id, 'project_id': project_id, 'status': 'RUNNING', 'asset_id': value['asset_id'], 'output_class': value['output_class'],
            'workflow_id': workflow_id, 'manifest': receipt['manifest'], 'qa': [], 'outputs': [], 'review_items': []})

    MAX_WAIT_SECONDS = 45

    def inspect_wait(self, run_id, wait_seconds=0, *, poll_seconds=2.0, sleep=time.sleep, clock=time.monotonic):
        """inspect, re-read while result_v1.execution is RUNNING for at most wait_seconds.

        Read-only like inspect: waiting never submits, retries or reconciles a run. It returns the
        last reading when the run leaves RUNNING or the time is up; the caller sees which by result_v1."""
        if isinstance(wait_seconds, bool) or not isinstance(wait_seconds, (int, float)) \
                or not 0 <= wait_seconds <= self.MAX_WAIT_SECONDS:
            raise ValueError(f'wait_seconds must be between 0 and {self.MAX_WAIT_SECONDS}')
        deadline = clock() + wait_seconds
        while True:
            result = self.inspect(run_id)
            remaining = deadline - clock()
            if result['result_v1']['execution'] != 'RUNNING' or remaining <= 0:
                return self._with_runtime(result)
            sleep(min(poll_seconds, remaining))

    def _receipt(self, run_id):
        if not isinstance(run_id, str) or not re.fullmatch('[a-f0-9]{32}', run_id):
            raise ValueError('Unknown/invalid run_id')
        matches = list(self.output.glob(f'*/requests/{run_id}.json'))
        legacy = self.output / 'requests' / f'{run_id}.json'
        if legacy.is_file():
            matches.append(legacy)
        if len(matches) != 1:
            raise ValueError('Unknown run_id')
        receipt_path = self.output_path(matches[0])
        return receipt_path, json.loads(receipt_path.read_text(encoding='utf-8'))

    def inspect(self, run_id):
        receipt_path, receipt = self._receipt(run_id)
        manifest = self.output_path(receipt['manifest'])
        project_id = receipt.get('project_id', 'default')
        child = self._children.get(run_id)
        poll = getattr(child, 'poll', None)
        exit_code = poll() if callable(poll) else None
        if not manifest.exists():
            if receipt.get('status') == 'STARTING' and child is not None and exit_code is not None:
                self._children.pop(run_id, None)
                receipt.update({'status': 'FAILED', 'exit_code': exit_code,
                    'error': f'Generation process exited with code {exit_code} before writing run manifest'})
                write(receipt_path, receipt)
            summary = self._unwritten(receipt, manifest, child is not None)
            return self._legacy({'run_id': run_id, 'project_id': project_id, 'status': receipt['status'], 'manifest': str(manifest),
                'outputs': [], 'qa': [], 'review_items': [], 'error': receipt.get('error')}, summary)
        if child is not None and exit_code is not None:
            self._children.pop(run_id, None)
            receipt['exit_code'] = exit_code
            write(receipt_path, receipt)
        result = api.inspect_manifest(manifest, self.resolver)
        if result['status'] == 'RUNNING' and receipt.get('exit_code') is not None:
            # 프로세스가 끝났는데 manifest가 RUNNING이면 비정상 종료다. 계속 진행 중으로 보고하지 않는다.
            result.update(status='FAILED', error=f"Generation process exited with code {receipt['exit_code']} "
                                                 'while the run manifest was still RUNNING')
        result['outputs'] = [str(self.output_path(p)) for p in result['outputs']]
        summary = self._summary(manifest, result, project_id, child is not None and exit_code is None,
                                receipt.get('asset_id'))
        response = self._legacy({'run_id': run_id, 'project_id': project_id, **result}, summary)
        if result['output_class'] == 'MODEL_3D' and summary['execution'] == 'COMPLETED' and result['workflow_id'] != 'model_3d_rig_skintokens':
            response['optional_next_step'] = {'when': 'Only if the user wants a skeleton and the model is a humanoid without props touching the body',
                                              'tool': 'asset_reprocess', 'arguments': {'rig_model': {'run_id': run_id}}}
        if result['output_class'] == 'BGM' and result['workflow_id'] != 'bgm_loop_cut' and any(
                line.startswith('Loop ') for row in result['qa'] for line in row.get('reasons', []) + row.get('warnings', [])):
            response['optional_next_step'] = {'when': 'If the track has to repeat in the game: its end does not run into its start. '
                                                      'This cuts a loop from the same track; do not generate again for the seam',
                                              'tool': 'asset_reprocess', 'arguments': {'run_id': run_id}}
        return response

    # ---- result_v1 (H1): read-only; nothing here submits, approves or repairs a run ----

    def _unwritten(self, receipt, manifest, tracked):
        """result_v1 for a request whose run manifest does not exist yet."""
        from assetpipe.manifests import execution
        from assetpipe.results import classify
        try:
            output_class = json.loads(self.output_path(receipt['brief']).read_text(encoding='utf-8')).get('output_class')
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            output_class = None
        status = receipt.get('status')
        if status != 'STARTING':
            return classify(status, output_class, {'dispatch': 'UNKNOWN'})
        if tracked:
            # 같은 프로세스가 자식 핸들을 갖고 있다: 시작 직후의 경합이며 아직 살아 있다.
            return classify(status, output_class, {'live': True, 'dispatch': 'UNKNOWN'})
        state = execution.assess(manifest.parent) if manifest.parent.is_dir() else {'recorded': False}
        if state['recorded']:
            return classify(state['raw_status'], output_class, state['evidence'])
        return classify(status, output_class, {'dispatch': 'UNKNOWN'})

    def _summary(self, manifest, result, project_id, alive, asset_id=None):
        """result_v1 for an existing run manifest, re-read through the engine's verifiers."""
        from assetpipe.manifests import execution
        from assetpipe.results import blocked, classify, readers
        from assetpipe.results.state import IN_FLIGHT
        raw, output_class = result.get('engine_status'), result.get('output_class')
        kind = {'NONPIXEL_IMAGE': 'STATIC_RUN', 'PIXEL_STATIC': 'STATIC_RUN', 'SFX': 'AUDIO_RUN', 'BGM': 'AUDIO_RUN', 'MODEL_3D': 'MODEL_RUN',
                'NONPIXEL_ANIMATION': 'MOTION_RUN'}.get(output_class)
        if kind is not None:
            from assetpipe import adoption
            summary = readers.summarize(manifest, kind=kind, resolver=self.resolver,
                                        decisions=adoption.decisions(self.ledger))
        else:
            # 레거시 애니메이션 경로에는 검증 reader가 없다. 상태와 실행 기록만으로 분류하고 파일은 싣지 않는다.
            state = execution.assess(manifest.parent)
            summary = classify(state['raw_status'] if state['recorded'] else raw, output_class,
                               state['evidence'] if state['recorded'] else {'dispatch': 'UNKNOWN'})
        if alive and raw in IN_FLIGHT and summary['execution'] == 'UNKNOWN':
            summary = classify(raw, output_class, {'live': True, 'dispatch': summary['dispatch']})
        recorded = json.loads(manifest.read_text(encoding='utf-8'))
        # 요청이 가리킨 프로젝트·에셋의 실행이어야 한다. 같은 프로젝트의 다른 에셋 결과를 돌려주지 않는다.
        if any(recorded.get(key) is not None and expected is not None and recorded[key] != expected
               for key, expected in (('project_id', project_id), ('asset_id', asset_id))):
            summary = blocked(summary, 'BUNDLE_INVALID', 'INTEGRITY')
        return summary

    @staticmethod
    def _legacy(response, summary):
        """Add result_v1 and keep older consumers from adopting files they must not adopt."""
        response['result_v1'] = summary
        adoptable = summary['execution'] == 'COMPLETED' and summary['review'] != 'NOT_ELIGIBLE'
        if not adoptable and response.get('outputs'):
            response['review_files'] = response['outputs']  # 열람용. 채택 대상이 아니다.
            response['outputs'] = []
        if summary['execution'] == 'UNKNOWN' and summary['next_actions'] == ['RECONCILE_ONLY'] and response.get('status') != 'FAILED':
            # 끝났는지 알 수 없다. 구형 소비자는 FAILED로 멈추고, 기록 파일에는 FAILED를 쓰지 않는다.
            response.update(status='FAILED', error_code='RUN_STATE_UNKNOWN', outputs=[],
                            error='Run state is unknown; reconcile this run_id and do not submit again')
        return response
