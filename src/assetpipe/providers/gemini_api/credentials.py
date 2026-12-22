"""Gemini API 키를 찾는다. 값은 반환만 하고, 기록에는 이름과 찾은 위치만 남긴다.

MCP 호스트는 환경변수를 서버에 넘기지 않거나, 켜진 뒤에 등록한 사용자 환경변수를 모를 수 있다.
그래서 프로세스 환경 → Windows 사용자 환경변수 → .env 순으로 확인한다.
"""
from __future__ import annotations

import os
from pathlib import Path


def user_environment(name: str) -> str | None:
    """HKCU\\Environment에 저장된 값. Windows가 아니거나 없으면 None."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment') as key:
            value = winreg.QueryValueEx(key, name)[0]
    except (ImportError, OSError):
        return None
    return value if isinstance(value, str) else None


def env_file_value(path: Path, name: str) -> str | None:
    """.env에서 요청한 이름 하나만 읽는다. 다른 줄은 해석하지도 환경에 넣지도 않는다."""
    try:
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    found = None
    for line in lines:
        key, separator, value = line.strip().removeprefix('export ').partition('=')
        if separator and key.strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            found = value
    return found


def find_key(names, env_file: Path | None) -> tuple[str, dict[str, str]] | None:
    """(키, {'name', 'source'})를 돌려준다. 없으면 None."""
    sources = [('PROCESS_ENV', os.environ.get), ('WINDOWS_USER_ENV', user_environment)]
    if env_file is not None:
        sources.append(('ENV_FILE', lambda name: env_file_value(env_file, name)))
    for source, read in sources:
        for name in names:
            value = (read(name) or '').strip()
            if value:
                return value, {'name': name, 'source': source}
    return None
