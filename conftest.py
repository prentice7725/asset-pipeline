"""Shared pytest set-up for tests/ and integrations/mcp/tests/.

Parallel runs (pytest -n, pytest-xdist) put each worker's temp folders under
<basetemp>/popen-gwN. Windows path-budget tests (the Grok session path holds the job path
twice) leave only a few characters of headroom in pytest's default folder, so that extra
level pushed them over the budget. For parallel runs only, the controller starts from one
short, unique folder in the system temp directory instead of
pytest-of-<user>/pytest-<n>, which keeps worker paths no longer than a serial run's.
The folder is removed when the run passes and kept for inspection when it fails.
An explicit --basetemp is always respected.
"""
import os
import shutil
import tempfile

import pytest

_SHORT_BASETEMP = '_assetpipe_short_basetemp'


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    if os.environ.get('PYTEST_XDIST_WORKER') or config.option.basetemp:
        return
    if not getattr(config.option, 'numprocesses', None):
        return
    config.option.basetemp = tempfile.mkdtemp(prefix='ap-')
    setattr(config, _SHORT_BASETEMP, config.option.basetemp)


def pytest_sessionfinish(session, exitstatus):
    path = getattr(session.config, _SHORT_BASETEMP, None)
    if path and exitstatus == 0:
        _remove(path)


def _remove(path):
    # Grok session folders inside it exceed MAX_PATH; the extended-length prefix lets them go.
    target = os.path.abspath(path)
    if os.name == 'nt':
        target = '\\\\?\\' + target
    shutil.rmtree(target, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_real_gemini_key(monkeypatch):
    """Tests never read the user's Gemini key, so none of them can reach the paid API by accident."""
    monkeypatch.setattr('assetpipe.providers.gemini_api.find_key', lambda names, env_file: None)
