"""asset_reprocess with a BGM run_id: starts bgm-loop as a new run. The child process is never started."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from integrations.mcp.tools.adapter import Adapter
from tests.unit.test_bgm import ROOT, box, ffmpeg  # noqa: F401  (fixtures)
from tests.unit.test_bgm_loop import finished  # noqa: F401


@pytest.fixture
def known(tmp_path, monkeypatch, finished):  # noqa: F811
    """An adapter that knows one finished BGM run whose end does not run into its start."""
    run, _ = finished
    config, run_id = tmp_path / 'adapter.yaml', 'd' * 32
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(tmp_path)], 'output_root': str(tmp_path)}))
    adapter = Adapter(config)
    requests = tmp_path / 'fixture_project/requests'
    requests.mkdir(parents=True)
    (requests / f'{run_id}.json').write_text(json.dumps({'run_id': run_id, 'project_id': 'fixture_project', 'asset_id': 'forest',
                                                         'manifest': str(run / 'run_manifest.json')}))
    adapter.commands, real = [], subprocess.Popen
    def popen(command, *args, **kwargs):  # ffprobe and ffmpeg still run; only the new run is not started
        if 'assetpipe' not in command:
            return real(command, *args, **kwargs)
        adapter.commands.append(command)
        return type('P', (), {'pid': 1})()
    monkeypatch.setattr(subprocess, 'Popen', popen)
    return adapter, run_id, run


def test_inspection_explains_the_seam_and_the_suggested_call_works(known):
    adapter, run_id, run = known
    result = adapter.inspect(run_id)
    assert result['status'] == 'REVIEW_REQUIRED' and result['qa'][0]['status'] == 'NEEDS_REVIEW'
    assert any('near-silent' in line for line in result['qa'][0]['warnings'])
    step = result['optional_next_step']
    assert step['tool'] == 'asset_reprocess'
    started = adapter.reprocess(**step['arguments'])
    assert started['status'] == 'RUNNING' and started['reprocess_of'] == run_id
    command = adapter.commands[0]
    assert command[command.index('bgm-loop'):] == ['bgm-loop', '--run', str(run / 'run_manifest.json'), '--output',
                                                   str(Path(started['manifest']).parent)]


def test_refusals_start_nothing(known):
    adapter, run_id, run = known
    with pytest.raises(ValueError, match='does not apply'):
        adapter.reprocess(run_id, clean_enclosed_hair_gaps=True)
    shutil.rmtree(run / '020_audio')
    with pytest.raises(ValueError, match='no finished track'):
        adapter.reprocess(run_id)
    assert adapter.commands == []
