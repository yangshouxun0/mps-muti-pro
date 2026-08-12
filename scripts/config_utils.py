from __future__ import annotations

import json
import os
from pathlib import Path


DEFAULT_INSTANCE_TYPE = "plus"


def default_config_path() -> Path:
    codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
    return codex_home / "mps-muti-pro" / "config.json"


def create_config_template(path: Path) -> bool:
    path = path.expanduser().resolve()
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "runninghub_api_key": "",
                "instance_type": DEFAULT_INSTANCE_TYPE,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return True


def load_runninghub_config(path: Path | None) -> tuple[Path, str, str]:
    config_path = (path or default_config_path()).expanduser().resolve()
    if not config_path.is_file():
        raise RuntimeError(
            f"Missing MPS Muti Pro configuration: {config_path}. "
            "Run check_environment.py --create-config-template, then add runninghub_api_key."
        )
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Invalid JSON configuration: {config_path}") from error
    if not isinstance(raw, dict):
        raise RuntimeError(f"Configuration must be a JSON object: {config_path}")

    api_key = raw.get("runninghub_api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError(f"Set runninghub_api_key in {config_path}; do not paste it into chat.")
    instance_type = raw.get("instance_type", DEFAULT_INSTANCE_TYPE)
    if not isinstance(instance_type, str) or not instance_type.strip():
        raise RuntimeError(f"instance_type must be a non-empty string in {config_path}")
    return config_path, api_key.strip(), instance_type.strip()
