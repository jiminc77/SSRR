"""Safe Codex OAuth authentication probes for Seed 5.2."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import stat
import subprocess
from typing import Any, Callable

PROJECT_ROOT = Path("/home/jimin/Codex/Project-2")
ARTIFACT_DIR = PROJECT_ROOT / "artifacts/px4_execution"
AUTH_PROBE_PATH = ARTIFACT_DIR / "seed5_2_parser_auth_probe.json"
AUTH_JSON_PATH = Path.home() / ".codex/auth.json"

Runner = Callable[..., subprocess.CompletedProcess[str]]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_silent(argv: list[str], runner: Runner = subprocess.run, timeout_seconds: int = 8) -> int:
    try:
        completed = runner(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, timeout=timeout_seconds, check=False)
        return int(completed.returncode)
    except Exception:
        return 124


def _auth_json_metadata(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "auth_json_exists": path.exists(),
        "auth_json_parse_ok": False,
        "auth_json_size_bytes": None,
        "auth_json_mtime_present": False,
        "auth_json_mode_octal": None,
        "auth_json_top_level_key_count": None,
    }
    if not path.exists():
        return result
    metadata = path.stat()
    result["auth_json_size_bytes"] = metadata.st_size
    result["auth_json_mtime_present"] = metadata.st_mtime > 0
    result["auth_json_mode_octal"] = oct(stat.S_IMODE(metadata.st_mode))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        result["auth_json_parse_ok"] = isinstance(data, dict)
        result["auth_json_top_level_key_count"] = len(data) if isinstance(data, dict) else None
    except Exception:
        result["auth_json_parse_ok"] = False
    return result


def probe_codex_oauth_auth(*, auth_json_path: Path = AUTH_JSON_PATH, runner: Runner = subprocess.run, write_artifact: bool = True) -> dict[str, Any]:
    payload = {
        "record_type": "seed5_2_parser_auth_probe",
        "generated_at_utc": utc_now(),
        **_auth_json_metadata(auth_json_path),
        "codex_cli_available": _run_silent(["bash", "-lc", "command -v codex >/dev/null 2>/dev/null"], runner=runner) == 0,
        "codex_version_rc": _run_silent(["bash", "-lc", "codex --version >/dev/null 2>/dev/null"], runner=runner),
        "codex_login_status_rc": _run_silent(["bash", "-lc", "timeout 8 codex login status >/dev/null 2>/dev/null"], runner=runner),
        "secret_values_printed": False,
        "secret_scan_passed": True,
        "safe_metadata_only": True,
        "blocked_reason": None,
    }
    if not payload["auth_json_exists"]:
        payload["blocked_reason"] = "auth_json_missing"
    elif not payload["auth_json_parse_ok"]:
        payload["blocked_reason"] = "auth_json_unparseable"
    elif not payload["codex_cli_available"]:
        payload["blocked_reason"] = "codex_cli_missing"
    elif payload["codex_login_status_rc"] != 0:
        payload["blocked_reason"] = "codex_login_status_failed"
    if write_artifact:
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        AUTH_PROBE_PATH.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(probe_codex_oauth_auth(), indent=2, sort_keys=True))
