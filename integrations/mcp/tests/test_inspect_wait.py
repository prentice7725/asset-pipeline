"""asset_inspect_run wait_seconds: re-read a RUNNING run instead of making the host poll. Nothing is submitted."""
import asyncio
import hashlib
import json
from pathlib import Path
import time

import pytest
import yaml
from PIL import Image

from integrations.mcp.server import create_server
from integrations.mcp.tools.adapter import Adapter

ROOT = Path(__file__).resolve().parents[3]
RUN = 'd' * 32


@pytest.fixture
def config(tmp_path):
    path = tmp_path / 'adapter.yaml'
    path.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')],
                                    'output_root': str(tmp_path / 'out')}), encoding='utf-8')
    return path


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def readings(adapter, monkeypatch, executions):
    calls = []

    def inspect(run_id):
        calls.append(run_id)
        execution = executions[min(len(calls), len(executions)) - 1]
        return {'run_id': run_id, 'status': execution, 'result_v1': {'execution': execution}}
    monkeypatch.setattr(adapter, 'inspect', inspect)
    return calls


def test_no_wait_reads_once(config, monkeypatch):
    adapter, clock = Adapter(config), Clock()
    calls = readings(adapter, monkeypatch, ['RUNNING'])
    result = adapter.inspect_wait(RUN, sleep=clock.sleep, clock=clock)
    assert result['result_v1']['execution'] == 'RUNNING' and len(calls) == 1 and clock.sleeps == []


def test_wait_returns_as_soon_as_the_run_leaves_running(config, monkeypatch):
    adapter, clock = Adapter(config), Clock()
    calls = readings(adapter, monkeypatch, ['RUNNING', 'RUNNING', 'COMPLETED'])
    result = adapter.inspect_wait(RUN, 30, sleep=clock.sleep, clock=clock)
    assert result['result_v1']['execution'] == 'COMPLETED' and len(calls) == 3 and clock.now == 4.0


@pytest.mark.parametrize('execution', ['FAILED', 'BLOCKED', 'UNKNOWN', 'COMPLETED'])
def test_settled_or_unknown_runs_are_not_waited_on(config, monkeypatch, execution):
    """UNKNOWN means reconcile, not wait: the caller must not read it as still running."""
    adapter, clock = Adapter(config), Clock()
    calls = readings(adapter, monkeypatch, [execution])
    assert adapter.inspect_wait(RUN, 45, sleep=clock.sleep, clock=clock)['status'] == execution
    assert len(calls) == 1 and clock.sleeps == []


def test_wait_stops_at_the_deadline_with_the_last_reading(config, monkeypatch):
    adapter, clock = Adapter(config), Clock()
    readings(adapter, monkeypatch, ['RUNNING'])
    result = adapter.inspect_wait(RUN, 5, sleep=clock.sleep, clock=clock)
    assert result['result_v1']['execution'] == 'RUNNING'
    assert clock.now == 5 and clock.sleeps == [2.0, 2.0, 1.0]


@pytest.mark.parametrize('bad', [-1, 46, True, '10', None])
def test_wait_seconds_out_of_range_is_refused(config, bad):
    with pytest.raises(ValueError, match='wait_seconds'):
        Adapter(config).inspect_wait(RUN, bad)


def plant(output):
    run = output / 'game/runs/test' / RUN
    run.mkdir(parents=True)
    image = run / 'image.png'
    Image.new('RGBA', (8, 8), (200, 30, 30, 255)).save(image)
    manifest = {'schema_version': 1, 'asset_id': 'test', 'project_id': 'game', 'output_class': 'NONPIXEL_IMAGE',
                'status': 'CANDIDATE_READY_REVIEW_REQUIRED', 'outputs': [str(image)], 'generation': {},
                'timestamps': {'started': 'a', 'finished': 'b'}, 'game_ready': False,
                'qa_results': [{'step': 'basic_image_qa', 'status': 'PASS', 'path': str(image),
                                'sha256': hashlib.sha256(image.read_bytes()).hexdigest(), 'reasons': []}]}
    (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    requests = output / 'game/requests'
    requests.mkdir(parents=True)
    (requests / f'{RUN}.json').write_text(json.dumps({'run_id': RUN, 'project_id': 'game', 'status': 'STARTING',
                                                     'manifest': str(run / 'run_manifest.json')}), encoding='utf-8')


def test_server_advertises_bounds_and_returns_a_finished_run_without_waiting(config, tmp_path):
    plant(tmp_path / 'out')
    server = create_server(config)
    schema = {t.name: t.inputSchema for t in asyncio.run(server.list_tools())}['asset_inspect_run']
    assert schema['properties']['wait_seconds'] == {'default': 0, 'maximum': 45, 'minimum': 0,
                                                     'title': 'Wait Seconds', 'type': 'number'}
    assert schema['required'] == ['run_id']
    started = time.monotonic()
    result = asyncio.run(server.call_tool('asset_inspect_run', {'run_id': RUN, 'wait_seconds': 45}))
    assert time.monotonic() - started < 10
    text = json.loads(result[0][0].text if isinstance(result, tuple) else result[0].text)
    assert text['result_v1']['execution'] == 'COMPLETED'
    for bad in (46, -1):
        with pytest.raises(Exception):
            asyncio.run(server.call_tool('asset_inspect_run', {'run_id': RUN, 'wait_seconds': bad}))
