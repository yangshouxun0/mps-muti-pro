from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
import shutil
import subprocess


WORK_DIRECTORY_NAME = "video_reproduction_output"


def natural_key(value: str) -> list[object]:
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value)]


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


def source_videos(source_directory: Path) -> list[Path]:
    videos = [path for path in source_directory.iterdir() if path.is_file() and path.suffix.casefold() == ".mp4"]
    return sorted(videos, key=lambda path: natural_key(path.name))


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract the first frame from every MP4 segment.")
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--work-directory", type=Path)
    parser.add_argument("--ffmpeg-path", type=Path)
    args = parser.parse_args()

    source_directory = args.source_directory.expanduser().resolve()
    if not source_directory.is_dir():
        raise RuntimeError(f"Source directory does not exist: {source_directory}")
    videos = source_videos(source_directory)
    if not videos:
        raise RuntimeError(f"No MP4 files were found directly in {source_directory}")

    work_directory = args.work_directory.expanduser().resolve() if args.work_directory else source_directory / WORK_DIRECTORY_NAME
    frame_directory = work_directory / "first_frames"
    frame_directory.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_ffmpeg(args.ffmpeg_path)

    segments: list[dict[str, object]] = []
    for index, video_path in enumerate(videos, start=1):
        frame_path = frame_directory / f"segment-{index:03d}-first.jpg"
        command = [
            ffmpeg,
            "-y",
            "-i",
            str(video_path),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(frame_path),
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0 or not frame_path.is_file() or frame_path.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg could not extract the first frame from {video_path.name}: {result.stderr[-1000:]}")
        segments.append(
            {
                "index": index,
                "segment": video_path.name,
                "source_path": str(video_path),
                "first_frame": str(frame_path),
                "target_image_stem": f"segment-{index:03d}-target",
            }
        )

    work_directory.mkdir(parents=True, exist_ok=True)
    (work_directory / "segments.json").write_text(json.dumps(segments, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(segments, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
