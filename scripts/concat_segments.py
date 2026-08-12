from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess


WORK_DIRECTORY_NAME = "video_reproduction_output"


def resolve_ffmpeg(explicit_path: Path | None) -> str:
    if explicit_path is not None:
        resolved = explicit_path.expanduser().resolve()
        if resolved.is_file():
            return str(resolved)
        raise RuntimeError(f"FFmpeg executable does not exist: {resolved}")
    if ffmpeg := shutil.which("ffmpeg"):
        return ffmpeg
    try:
        import imageio_ffmpeg

        candidate = Path(imageio_ffmpeg.get_ffmpeg_exe())
        if candidate.is_file():
            return str(candidate)
    except (ImportError, RuntimeError):
        pass
    raise RuntimeError("FFmpeg is unavailable. Install FFmpeg, install imageio-ffmpeg, or pass --ffmpeg-path.")


def concat_file_path(path: Path) -> str:
    normalized = path.resolve().as_posix()
    return "file '" + normalized.replace("'", "'\\\\''") + "'"


def main() -> None:
    parser = argparse.ArgumentParser(description="Concatenate completed RunningHub segments in source order.")
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--work-directory", type=Path)
    parser.add_argument("--ffmpeg-path", type=Path)
    args = parser.parse_args()

    source_directory = args.source_directory.expanduser().resolve()
    work_directory = args.work_directory.expanduser().resolve() if args.work_directory else source_directory / WORK_DIRECTORY_NAME
    tasks_path = work_directory / "tasks.json"
    if not tasks_path.is_file():
        raise RuntimeError(f"Missing {tasks_path}. Run run_runninghub.py first.")
    manifest = json.loads(tasks_path.read_text(encoding="utf-8-sig"))
    tasks = manifest.get("tasks") if isinstance(manifest, dict) else None
    if not isinstance(tasks, list) or not tasks:
        raise RuntimeError("tasks.json contains no tasks.")

    ordered = sorted((task for task in tasks if isinstance(task, dict)), key=lambda task: int(task["index"]))
    incomplete = [task["segment"] for task in ordered if task.get("status") != "SUCCESS"]
    if incomplete:
        raise RuntimeError(f"Cannot concatenate incomplete segments: {', '.join(map(str, incomplete))}")
    segments = [Path(str(task.get("result_path", ""))) for task in ordered]
    missing = [str(path) for path in segments if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise RuntimeError(f"Missing completed video files: {', '.join(missing)}")

    concat_path = work_directory / "concat.txt"
    concat_path.write_text("\n".join(concat_file_path(path) for path in segments) + "\n", encoding="utf-8")
    output_path = work_directory / "final_motion_transfer.mp4"
    command = [
        resolve_ffmpeg(args.ffmpeg_path),
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg concat failed: {result.stderr[-1500:]}")
    print(output_path)


if __name__ == "__main__":
    main()
