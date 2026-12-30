"""Find Blender and run this package's scripts in it. One attempt; no other tool is tried."""
import json
import os
import shutil
import subprocess
from pathlib import Path

from ..providers.base import ProviderFailed, ProviderUnavailable

ENVIRONMENT = 'ASSETPIPE_BLENDER'
VIEWS = ('front', 'left', 'back', 'right', 'above')
POSES = ('rest', 'arms_up', 'walk', 'crouch', 'twist', 'nod')
POSE_VIEWS = ('front', 'back')


def find_blender(config):
    """ASSETPIPE_BLENDER, then blender.executable in config/pipeline.yaml, then PATH.

    A location that is set but does not exist is an error; the next one is not tried."""
    for origin, value in ((ENVIRONMENT, os.environ.get(ENVIRONMENT)),
                          ('blender.executable', config.section('blender').get('executable'))):
        if value:
            path = Path(value).expanduser()
            if path.is_file():
                return path.resolve()
            raise ProviderUnavailable('BLENDER_UNAVAILABLE', f'BLENDER_UNAVAILABLE: {origin} points to a file that does not exist: {value}')
    found = shutil.which('blender')
    if not found:
        raise ProviderUnavailable('BLENDER_UNAVAILABLE', 'BLENDER_UNAVAILABLE: Blender was not found; set blender.executable in '
                                  f'config/pipeline.yaml or the {ENVIRONMENT} environment variable')
    return Path(found).resolve()


def _run(config, script, job, directory):
    """Run one script with its job file; keep the job, the log and the result in ``directory``."""
    executable = find_blender(config)
    timeout = float(config.section('blender').get('timeout_seconds', 900))
    stem = script.removeprefix('_blender_')
    result = directory / f'{stem}_result.json'
    job_path, log = directory / f'{stem}_job.json', directory / f'{stem}.log'
    job_path.write_text(json.dumps({**job, 'result': str(result)}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    command = [str(executable), '-b', '--factory-startup', '--python-exit-code', '1', '-P',
               str(Path(__file__).with_name(script + '.py')), '--', str(job_path)]
    try:
        with log.open('wb') as stream:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT, timeout=timeout,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    except subprocess.TimeoutExpired:
        raise ProviderFailed('BLENDER_TIMEOUT', f'BLENDER_TIMEOUT: Blender did not finish within {timeout:g}s; no retry') from None
    except OSError as exc:
        raise ProviderUnavailable('BLENDER_UNAVAILABLE', f'BLENDER_UNAVAILABLE: Blender could not be started: {exc}') from exc
    if done.returncode or not result.is_file():
        lines = [line for line in log.read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()]
        cause = next((line for line in reversed(lines) if 'Error' in line or 'MODEL_3D_' in line), lines[-1] if lines else 'no output')
        raise ProviderFailed('BLENDER_FAILED', f'BLENDER_FAILED: exit code {done.returncode}: {cause.strip()[:400]} (log: {log.name})')
    return json.loads(result.read_text(encoding='utf-8'))


def reduce_model(config, source, output, directory, *, name, target_triangles, texture_size, texture_focus=None,
                 normal_smoothing_iterations=20):
    """Decimate, unwrap, bake and export one GLB. Returns what Blender reported."""
    return _run(config, '_blender_reduce', {
        'source': str(source), 'output': str(output), 'texture_output': str(directory / 'base_color.png'), 'name': name,
        'target_triangles': target_triangles, 'texture_size': texture_size, 'texture_focus': texture_focus,
        'normal_smoothing_iterations': normal_smoothing_iterations}, directory)


def render_views(config, models, directory, *, resolution=512, samples=16):
    """Render {key: glb path} from VIEWS, framed on the first model. Returns (report, {key: {view: png}})."""
    report = _run(config, '_blender_render', {
        'models': [{'key': key, 'path': str(path)} for key, path in models.items()],
        'output_dir': str(directory), 'resolution': resolution, 'samples': samples}, directory)
    return report, {key: {view: directory / f'{key}_{view}.png' for view in VIEWS} for key in models}


def render_poses(config, model, directory, *, resolution=512, samples=16):
    """Bend a rigged GLB into POSES. Returns (report with the stretch of each pose, {view: {pose: png}})."""
    report = _run(config, '_blender_pose', {'model': str(model), 'output_dir': str(directory),
                                            'resolution': resolution, 'samples': samples}, directory)
    return report, {view: {pose: directory / f'{view}_{pose}.png' for pose in POSES} for view in POSE_VIEWS}
