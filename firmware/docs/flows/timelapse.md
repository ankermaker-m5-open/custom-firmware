# Flow: timelapse recording

```
G-code                 agent                       backend                     user
──────                 ─────                       ───────                     ────
                                                                               starts
                       detects `;LAYER:n`                                       print
                       (or N-second timer)                                       │
                            │                                                    │
                            ▼                                                    │
                   capture JPEG from V4L2                                        │
                   (optional: pause toolhead                                     │
                    to avoid blur — "stable")                                   │
                            │                                                    │
                            ▼                                                    │
                   HTTPS upload of the frame                                     │
                   {job_id, seq, image/jpeg}                                     │
                            │                                                    │
                            ├───────────────────────────►                        │
                            │                            ▼                       │
                            │                     write to                       │
                            │                     timelapses/<job>/<seq>.jpg     │
                            │                                                    │
                            │                                                    │
                   ...repeats per layer...                                       │
                            │                                                    │
                            ▼                                                    │
                       job complete                                              │
                            │                                                    │
                            ├───────────────────────────►                        │
                            │                            ▼                       │
                            │                     background ffmpeg:            │
                            │                     frames → timelapse.mp4        │
                            │                                                    │
                            │                                                    │
                            │                     notify (WS/APNs)              │
                            │                            │                      │
                            │                            └─────────────────────►│
                            │                                                    │
                                                         GET /jobs/<id>/timelapse.mp4
                                                         ◄───────────────────────│
```

## Modes

- **Per-layer** (recommended): triggered by the slicer's `;LAYER:`
  comment in the G-code. Agent intercepts those as it streams to
  Marlin.
- **Interval**: every N seconds regardless of print progress. Useful
  for prints without `;LAYER:` markers.
- **Off**: default; user turns it on per-job in the slicer or app.

## "Stable" variant (anti-blur)

Standard pattern (Octolapse, Mainsail, Bambu):

1. Slicer inserts a `G1 X<park> Y<park>` move at the end of each layer
   (via its post-processing script).
2. Slicer inserts `M400 ; wait for motion` after the park.
3. Slicer inserts a custom marker (e.g. `; TIMELAPSE_FRAME`) that the
   agent recognizes.
4. Agent sees the marker, waits a beat, captures, resumes.

We ship a slicer-side post-processor for PrusaSlicer and Orca that
injects these (one-liner `.py`). Printer-side agent interprets the
marker.

## Encoding

- Frames stored as JPEG (1280×720 typical).
- Assembled to mp4 (H.264 via `ffmpeg -framerate 15 -c:v libx264`) at
  job completion.
- Default: delete frames after mp4 built. Configurable: keep frames.

## Storage

- Timelapse mp4s live on the backend under `timelapses/<job>/`.
- Agent spools frames on disk only until each upload succeeds.
- Backend lists timelapses in `GET /api/v1/jobs/<id>/timelapse` and
  streams the mp4 via `GET /api/v1/jobs/<id>/timelapse.mp4`.

## Why not do this on the printer

- Frames are uploaded as they're captured, so little builds up on
  /usr/data.
- Encoding on a MIPS with 72 MiB of usable RAM is possible but slow and takes CPU
  from print tasks. The backend (laptop/NAS/mini-PC) has plenty.
- Keeps the agent simple and focused.
