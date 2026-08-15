---
name: mps-muti-pro
description: Process a folder of source video segments by extracting each first frame with FFmpeg, creating replacement model-and-garment images through Quriov Image MCP, showing every generated image in chat for explicit user confirmation, then submitting approved segments to the configured RunningHub Animate V9 motion-transfer app and concatenating them in natural filename order. Use when a user supplies a video folder plus a model identity image and garment image and wants a completed motion-transfer fashion video.
---

# MPS Muti Pro

Run this fixed workflow. Do not use `source-video-replication`. Do not browse RunningHub API documentation: the bundled runner already contains the approved application and node mapping.

## Inputs and output

Collect these inputs only when not already supplied in the conversation:

- The source-video directory. Never hard-code it. Read only MP4 files directly in that directory and use natural filename order.
- One model identity reference image and one garment product/reference image.

Set `work_directory` to `<source-video-directory>/video_reproduction_output`. All run artifacts must live there: `first_frames/`, `target_images/`, `runninghub_results/`, `segments.json`, `tasks.json`, `progress.log`, `concat.txt`, and `final_motion_transfer.mp4`.

Require a user-level RunningHub configuration file before submitting. The default location is `%CODEX_HOME%\mps-muti-pro\config.json` (normally `C:\Users\<user>\.codex\mps-muti-pro\config.json`). Do not ask the user to paste a key into chat, print it, write it to run outputs, or commit it. The runner defaults to `plus` compute; only change that when the user explicitly requests it.

## First-run dependency check

1. Create the user configuration template once, then have the user enter their own key locally:

```powershell
python "C:\Users\Administrator\.codex\skills\mps-muti-pro\scripts\check_environment.py" --create-config-template
```

The resulting `config.json` format is:

```json
{
  "runninghub_api_key": "replace-with-your-own-key",
  "instance_type": "plus"
}
```

2. Run:

```powershell
python "C:\Users\Administrator\.codex\skills\mps-muti-pro\scripts\check_environment.py" --source-directory "<source-video-directory>"
```

   Use its returned `ffmpeg` path as `--ffmpeg-path` for subsequent commands when FFmpeg is not available on `PATH`. Confirm `runninghub_api_key_configured` is `true` before a submission. For another location, pass the same `--config-file "<path-to-config.json>"` argument to both environment-check and RunningHub commands.

3. Inspect the available MCP tools for `mcp__quriov_image__create_image_task` and `mcp__quriov_image__get_image_task`. Quriov Image MCP must be registered and locally configured with its provider credentials. Do not put the image-provider key in this skill, run output, or chat.

## Execute

1. Extract the first frame of every source segment:

```powershell
python "C:\Users\Administrator\.codex\skills\mps-muti-pro\scripts\extract_first_frames.py" --source-directory "<source-video-directory>"
```

2. Read `<work_directory>/segments.json`; create `<work_directory>/target_images/`. Start one independent `mcp__quriov_image__create_image_task` call per segment. Run these individual calls in parallel when capacity allows; do not combine segments into one image-generation request and do not queue one segment behind another. For every listed segment, provide the `urls` input in this exact order:

   1. `first_frame` from that segment
   2. the model identity reference
   3. the garment reference

   Pass absolute local image paths when the Quriov MCP supports them; it must encode them as `data:image/...;base64,...` before submission. Otherwise provide data URIs. Do not compress, resize, or otherwise alter reference images by default. Use `gpt-image-2-2K` and `9:16` for portrait source frames when that model is available; fall back to `gpt-image-2` if the configured Quriov channel does not provide it. Use an orientation-matching aspect ratio for other source frames.

   Use this prompt, substituting only the segment-specific details:

```text
Use reference image 1 as the exact composition and shot reference. Replace only the visible person and clothing with the identity from reference image 2 and the garment from reference image 3. Preserve the source frame's camera angle, framing, body pose, expression, hands, props, scene, background, lighting, shadows, and color grading. Keep the supplied garment's exact cut, fabric, color, pattern, neckline, hem, sleeves, fit, and accessories. Produce one photorealistic motion-transfer reference image with no collage, no text, no borders, no extra people, and no changed background.
```

   Each call returns a task ID. Poll that task individually with `mcp__quriov_image__get_image_task` until it is `completed` or `failed`; do not treat a queued task as an image result. Download its `image_url` directly to `<work_directory>/target_images/segment-<three-digit-index>-target.<extension>`, preserving the returned extension. After the download completes, verify the target file is non-empty and fully decodable (for PNG, require the PNG signature and `IEND` chunk; for JPEG, require a valid image decode and EOI marker). `segments.json` provides the index. Report failed task IDs without fabricating a replacement.

3. After all target images exist, display every target image in the current chat using Markdown image links with their absolute local paths. Do not submit any RunningHub task yet. Wait for the user to explicitly confirm the full set of images, or to request replacements. If replacements are requested, regenerate only the named segment images, display the replacement images, and wait for a new explicit confirmation. Do not perform independent visual scoring or QC.

4. Only after explicit user confirmation, submit all segments, wait for results, and download them:

```powershell
python "C:\Users\Administrator\.codex\skills\mps-muti-pro\scripts\run_runninghub.py" --source-directory "<source-video-directory>"
```

   For a short, recoverable status pass, add `--poll-once`. To submit without polling, add `--submit-only`. To resubmit only failed segments, add `--retry-failed`. Never resubmit completed segments.

5. Directly concatenate the downloaded segment results without QC:

```powershell
python "C:\Users\Administrator\.codex\skills\mps-muti-pro\scripts\concat_segments.py" --source-directory "<source-video-directory>"
```

Report the final path `<work_directory>/final_motion_transfer.mp4` and any failed segment/task IDs from `tasks.json`. Do not inspect or score the output video.
