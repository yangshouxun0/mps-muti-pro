from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import mimetypes
from pathlib import Path
import time
import urllib.parse
import urllib.request
import uuid

from config_utils import DEFAULT_INSTANCE_TYPE, load_runninghub_config


API_BASE = "https://www.runninghub.cn/openapi/v2"
APP_ID = "2068296542531964929"
WORK_DIRECTORY_NAME = "video_reproduction_output"
VIDEO_NODE_ID = "275"
IMAGE_NODE_ID = "299"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def request_json(url: str, api_key: str, payload: dict[str, object]) -> dict[str, object]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("RunningHub returned a non-object JSON response.")
    return payload


def log(work_directory: Path, message: str) -> None:
    entry = f"{utc_now()} {message}"
    with (work_directory / "progress.log").open("a", encoding="utf-8") as output:
        output.write(entry + "\n")
    print(entry, flush=True)


def load_segments(work_directory: Path) -> list[dict[str, object]]:
    path = work_directory / "segments.json"
    if not path.is_file():
        raise RuntimeError(f"Missing {path}. Run extract_first_frames.py first.")
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, list) or not raw:
        raise RuntimeError("segments.json must contain at least one segment.")
    return raw


def load_manifest(tasks_path: Path, segments: list[dict[str, object]]) -> dict[str, object]:
    if tasks_path.is_file():
        raw = json.loads(tasks_path.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict) and isinstance(raw.get("tasks"), list):
            return raw
        raise RuntimeError(f"Invalid task manifest: {tasks_path}")
    return {
        "schema_version": 1,
        "app_id": APP_ID,
        "created_at": utc_now(),
        "tasks": [
            {
                "index": segment["index"],
                "segment": segment["segment"],
                "source_path": segment["source_path"],
                "first_frame": segment["first_frame"],
                "target_image_stem": segment["target_image_stem"],
                "status": "PENDING",
            }
            for segment in segments
        ],
    }


def save_manifest(tasks_path: Path, manifest: dict[str, object]) -> None:
    manifest["updated_at"] = utc_now()
    tasks_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def find_target_image(work_directory: Path, task: dict[str, object]) -> Path:
    stem = str(task["target_image_stem"])
    matches = [path for path in (work_directory / "target_images").glob(f"{stem}.*") if path.is_file()]
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one target image matching {stem}.* in {work_directory / 'target_images'}.")
    return matches[0]


def upload_file(path: Path, api_key: str) -> str:
    boundary = f"----CodexRunningHub{uuid.uuid4().hex}"
    mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    body = b"".join(
        (
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{path.name.replace(chr(34), "")}"\r\n'.encode(),
            f"Content-Type: {mime_type}\r\n\r\n".encode(),
            path.read_bytes(),
            f"\r\n--{boundary}--\r\n".encode(),
        )
    )
    request = urllib.request.Request(
        f"{API_BASE}/media/upload/binary",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=300) as response:
        payload = json.loads(response.read().decode("utf-8"))
    file_name = payload.get("data", {}).get("fileName") if isinstance(payload, dict) else None
    if payload.get("code") != 0 or not isinstance(file_name, str) or not file_name:
        raise RuntimeError(f"RunningHub upload failed for {path.name}: {payload}")
    return file_name


def submit_task(api_key: str, video_upload: str, image_upload: str, instance_type: str) -> dict[str, object]:
    payload = {
        "instanceType": instance_type,
        "usePersonalQueue": False,
        "nodeInfoList": [
            {"nodeId": VIDEO_NODE_ID, "fieldName": "video", "fieldValue": video_upload},
            {"nodeId": IMAGE_NODE_ID, "fieldName": "image", "fieldValue": image_upload},
        ],
    }
    response = request_json(f"{API_BASE}/run/ai-app/{APP_ID}", api_key, payload)
    if not isinstance(response.get("taskId"), str) or not response["taskId"]:
        raise RuntimeError(f"RunningHub task creation failed: {response}")
    return response


def download_file(url: str, output_path: Path) -> None:
    parts = urllib.parse.urlsplit(url)
    safe_url = urllib.parse.urlunsplit((parts.scheme, parts.netloc, urllib.parse.quote(parts.path, safe="/%"), parts.query, parts.fragment))
    with urllib.request.urlopen(safe_url, timeout=300) as response:
        output_path.write_bytes(response.read())
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise RuntimeError(f"Downloaded result is empty: {output_path}")


def status_file(result_directory: Path, task: dict[str, object]) -> Path:
    return result_directory / f"segment-{int(task['index']):03d}.status.json"


def save_status(result_directory: Path, task: dict[str, object], result: dict[str, object]) -> None:
    status_file(result_directory, task).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def result_video_url(result: dict[str, object]) -> str:
    results = result.get("results")
    if not isinstance(results, list):
        raise RuntimeError(f"RunningHub success response has no results: {result}")
    for item in results:
        if isinstance(item, dict) and str(item.get("outputType", "")).casefold() == "mp4" and isinstance(item.get("url"), str):
            return item["url"]
    raise RuntimeError(f"RunningHub success response has no MP4 output: {result}")


def result_path(result_directory: Path, task: dict[str, object]) -> Path:
    return result_directory / f"segment-{int(task['index']):03d}.mp4"


def submit_pending_tasks(
    api_key: str,
    work_directory: Path,
    manifest: dict[str, object],
    tasks_path: Path,
    instance_type: str,
    retry_failed: bool,
) -> None:
    for raw_task in manifest["tasks"]:
        task = raw_task
        if not isinstance(task, dict):
            raise RuntimeError("Task manifest contains an invalid task.")
        status = str(task.get("status", "PENDING"))
        existing_output = result_path(work_directory / "runninghub_results", task)
        if existing_output.is_file() and existing_output.stat().st_size > 0:
            task["status"] = "SUCCESS"
            task["result_path"] = str(existing_output)
            continue
        if task.get("task_id") and status not in {"FAILED", "PENDING"}:
            continue
        if status == "FAILED" and not retry_failed:
            continue

        source_path = Path(str(task["source_path"]))
        if not source_path.is_file():
            raise RuntimeError(f"Source segment does not exist: {source_path}")
        target_path = find_target_image(work_directory, task)
        log(work_directory, f"{task['segment']}: uploading source video and target image")
        video_upload = upload_file(source_path, api_key)
        image_upload = upload_file(target_path, api_key)
        response = submit_task(api_key, video_upload, image_upload, instance_type)
        task.update(
            {
                "target_image": str(target_path),
                "video_upload": video_upload,
                "target_upload": image_upload,
                "task_id": response["taskId"],
                "status": str(response.get("status") or "SUBMITTED"),
                "submitted_at": utc_now(),
            }
        )
        save_manifest(tasks_path, manifest)
        log(work_directory, f"{task['segment']}: created task {task['task_id']}")
    save_manifest(tasks_path, manifest)


def refresh_task(
    api_key: str,
    work_directory: Path,
    result_directory: Path,
    task: dict[str, object],
    manifest: dict[str, object],
    tasks_path: Path,
) -> str:
    task_id = task.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        return str(task.get("status", "PENDING"))
    result = request_json(f"{API_BASE}/query", api_key, {"taskId": task_id})
    status = str(result.get("status") or "UNKNOWN")
    previous = str(task.get("status") or "")
    task["status"] = status
    task["last_checked_at"] = utc_now()
    save_status(result_directory, task, result)
    if status != previous:
        log(work_directory, f"{task['segment']}: {status}")
    if status == "SUCCESS":
        output_path = result_path(result_directory, task)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            download_file(result_video_url(result), output_path)
            log(work_directory, f"{task['segment']}: downloaded {output_path.name}")
        task["result_path"] = str(output_path)
    elif status == "FAILED":
        task["error_message"] = str(result.get("errorMessage") or result)
        log(work_directory, f"{task['segment']}: failed")
    save_manifest(tasks_path, manifest)
    return status


def poll_until_terminal(
    api_key: str,
    work_directory: Path,
    result_directory: Path,
    manifest: dict[str, object],
    tasks_path: Path,
    poll_interval: int,
    timeout_seconds: int,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    pending = [task for task in manifest["tasks"] if isinstance(task, dict) and task.get("task_id")]
    while pending:
        next_pending: list[dict[str, object]] = []
        for task in pending:
            status = refresh_task(api_key, work_directory, result_directory, task, manifest, tasks_path)
            if status not in {"SUCCESS", "FAILED"}:
                next_pending.append(task)
        if not next_pending:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{len(next_pending)} RunningHub task(s) did not finish before the timeout.")
        pending = next_pending
        time.sleep(poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit and retrieve MPS Muti Pro RunningHub motion-transfer tasks.")
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--work-directory", type=Path)
    parser.add_argument("--config-file", type=Path)
    parser.add_argument("--instance-type")
    parser.add_argument("--submit-only", action="store_true")
    parser.add_argument("--poll-once", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--poll-interval", type=int, default=15)
    parser.add_argument("--timeout-seconds", type=int, default=3600)
    args = parser.parse_args()

    if args.submit_only and args.poll_once:
        raise RuntimeError("--submit-only and --poll-once cannot be used together.")
    if args.poll_interval < 1 or args.timeout_seconds < 1:
        raise RuntimeError("Polling interval and timeout must be positive.")
    _, api_key, configured_instance_type = load_runninghub_config(args.config_file)
    instance_type = args.instance_type or configured_instance_type or DEFAULT_INSTANCE_TYPE

    source_directory = args.source_directory.expanduser().resolve()
    if not source_directory.is_dir():
        raise RuntimeError(f"Source directory does not exist: {source_directory}")
    work_directory = args.work_directory.expanduser().resolve() if args.work_directory else source_directory / WORK_DIRECTORY_NAME
    result_directory = work_directory / "runninghub_results"
    result_directory.mkdir(parents=True, exist_ok=True)
    segments = load_segments(work_directory)
    tasks_path = work_directory / "tasks.json"
    manifest = load_manifest(tasks_path, segments)

    submit_pending_tasks(api_key, work_directory, manifest, tasks_path, instance_type, args.retry_failed)
    if args.submit_only:
        return
    if args.poll_once:
        for task in manifest["tasks"]:
            if not isinstance(task, dict) or not task.get("task_id"):
                continue
            output_path = result_path(result_directory, task)
            if str(task.get("status")) != "FAILED" and (not output_path.is_file() or output_path.stat().st_size == 0):
                refresh_task(api_key, work_directory, result_directory, task, manifest, tasks_path)
        return
    poll_until_terminal(
        api_key,
        work_directory,
        result_directory,
        manifest,
        tasks_path,
        args.poll_interval,
        args.timeout_seconds,
    )
    failed = [task for task in manifest["tasks"] if isinstance(task, dict) and task.get("status") == "FAILED"]
    if failed:
        raise RuntimeError(f"{len(failed)} RunningHub task(s) failed. See {tasks_path}.")


if __name__ == "__main__":
    main()
