from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from config_utils import create_config_template, default_config_path, load_runninghub_config


MCP_NAME = "openai-image"


def run(command: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def resolve_ffmpeg(explicit_path: Path | None = None) -> str | None:
    if explicit_path is not None:
        resolved = explicit_path.expanduser().resolve()
        return str(resolved) if resolved.is_file() else None
    if ffmpeg := shutil.which("ffmpeg"):
        return ffmpeg
    try:
        import imageio_ffmpeg

        candidate = Path(imageio_ffmpeg.get_ffmpeg_exe())
        return str(candidate) if candidate.is_file() else None
    except (ImportError, RuntimeError):
        return None


def resolve_codex_cli() -> str | None:
    candidates: list[Path] = []
    if configured := os.environ.get("CODEX_CLI_PATH"):
        candidates.append(Path(configured))
    if found := shutil.which("codex"):
        candidates.append(Path(found))
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.extend(
            Path(local_app_data).glob("OpenAI/Codex/bin/*/codex.exe")
        )
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            result = run([str(candidate), "--version"])
        except OSError:
            continue
        if result.returncode == 0:
            return str(candidate)
    return None


def mcp_is_registered(codex_cli: str | None) -> bool:
    if not codex_cli:
        return False
    result = run([codex_cli, "mcp", "list"])
    if result.returncode != 0:
        return False
    return any(line.strip().startswith(MCP_NAME) for line in result.stdout.splitlines())


def main() -> None:
    parser = argparse.ArgumentParser(description="Check MPS Muti Pro runtime dependencies.")
    parser.add_argument("--source-directory", type=Path)
    parser.add_argument("--ffmpeg-path", type=Path)
    parser.add_argument("--config-file", type=Path)
    parser.add_argument("--create-config-template", action="store_true")
    args = parser.parse_args()

    config_path = (args.config_file or default_config_path()).expanduser().resolve()
    if args.create_config_template:
        create_config_template(config_path)
    try:
        _, _, configured_instance_type = load_runninghub_config(config_path)
        runninghub_configured = True
    except RuntimeError:
        configured_instance_type = None
        runninghub_configured = False

    codex_cli = resolve_codex_cli()
    report: dict[str, object] = {
        "python": sys.version.split()[0],
        "python_compatible": sys.version_info >= (3, 10),
        "ffmpeg": resolve_ffmpeg(args.ffmpeg_path),
        "runninghub_config_file": str(config_path),
        "runninghub_api_key_configured": runninghub_configured,
        "runninghub_instance_type": configured_instance_type,
        "quriov_image_mcp_registered": mcp_is_registered(codex_cli),
    }
    if args.source_directory is not None:
        report["source_directory"] = str(args.source_directory.expanduser().resolve())
        report["source_directory_exists"] = args.source_directory.expanduser().is_dir()

    if not report["python_compatible"]:
        raise RuntimeError("Python 3.10 or later is required.")
    if not report["ffmpeg"]:
        raise RuntimeError("FFmpeg is unavailable. Install FFmpeg, install imageio-ffmpeg, or pass --ffmpeg-path.")
    if args.source_directory is not None and not report["source_directory_exists"]:
        raise RuntimeError(f"Source directory does not exist: {args.source_directory}")

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
