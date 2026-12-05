"""환경변수 및 .env 로딩. 비밀 값은 코드에 절대 하드코딩하지 않는다."""

from __future__ import annotations

import os
import platform
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"

_loaded = False


def load_env() -> None:
    """프로젝트 루트의 .env 를 읽어 환경변수로 등록한다. 이미 설정된 값은 유지."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def gemini_api_key() -> str:
    load_env()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY가 설정되지 않았습니다. "
            "웹 UI의 'API 키 설정' 버튼 또는 .env 파일에 키를 등록하세요."
        )
    return key


# 설정 UI에서 관리하는 키 목록. 값은 이 컴퓨터의 .env 파일에만 저장된다.
MANAGED_ENV_KEYS = (
    "GEMINI_API_KEY",
    "KLING_ACCESS_KEY",
    "KLING_SECRET_KEY",
    "KLING_PROFILE_DIR",
)


def read_env_values() -> dict[str, str]:
    """`.env` 파일의 관리 대상 키 값을 읽는다 (환경변수 오버라이드 포함)."""
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key in MANAGED_ENV_KEYS:
                values[key] = value.strip().strip('"').strip("'")
    for key in MANAGED_ENV_KEYS:
        env_value = os.environ.get(key, "").strip()
        if env_value:
            values[key] = env_value
    return values


def write_env_values(updates: dict[str, str]) -> None:
    """관리 대상 키를 .env에 반영한다. 빈 문자열이면 해당 키를 삭제한다.

    기존 주석/무관한 줄은 보존하고, 파일 권한을 소유자 전용(600)으로 잠근다.
    실행 중인 프로세스의 환경변수도 함께 갱신한다.
    """
    updates = {k: v.strip() for k, v in updates.items() if k in MANAGED_ENV_KEYS}
    if not updates:
        return

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    remaining = dict(updates)
    output: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.partition("=")[0].strip()
            if key in remaining:
                value = remaining.pop(key)
                if value:
                    output.append(f"{key}={value}")
                # 빈 값이면 줄 자체를 제거(키 삭제)
                continue
        output.append(line)
    for key, value in remaining.items():
        if value:
            output.append(f"{key}={value}")

    ENV_FILE.write_text("\n".join(output).rstrip("\n") + "\n", encoding="utf-8")
    try:
        ENV_FILE.chmod(0o600)
    except OSError:
        pass

    for key, value in updates.items():
        if value:
            os.environ[key] = value
        else:
            os.environ.pop(key, None)


def default_kling_profile_dir() -> Path:
    """Kling 자동화용 Chrome 프로필 경로. .env의 KLING_PROFILE_DIR 우선."""
    load_env()
    custom = os.environ.get("KLING_PROFILE_DIR", "").strip()
    if custom:
        return Path(custom).expanduser()
    home = Path.home()
    system = platform.system().lower()
    if "darwin" in system:
        return home / "Library" / "Application Support" / "Google" / "Chrome_Playwright"
    if "windows" in system:
        return home / "AppData" / "Local" / "Google" / "Chrome_Playwright"
    return home / ".config" / "google-chrome-playwright"
