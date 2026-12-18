# Flow: slicer drives the printer directly

Goal: PrusaSlicer, OrcaSlicer, Cura, and SuperSlicer can send jobs to
the M5 without the user exporting a `.gcode` to a USB stick.

## Approach: Moonraker-compatible API on the backend

Rather than invent a new slicer API, we implement the subset of
Klipper's Moonraker API that slicers already use:

| Moonraker endpoint              | What our backend does                       |
|---------------------------------|---------------------------------------------|
| `GET /printer/info`             | returns our printer id + state              |
| `GET /printer/objects/list`     | lists subscribable objects                  |
| `POST /printer/objects/subscribe` | subscribes to live updates (temps, pos, job) |
| `POST /server/files/upload`     | accepts a g-code upload (multipart)         |
| `POST /printer/print/start`     | starts a print of an uploaded file          |
| `POST /printer/print/pause`     | pauses                                      |
| `POST /printer/print/resume`    | resumes                                     |
| `POST /printer/print/cancel`    | cancels                                     |
| `GET /server/files/list`        | lists stored g-code                         |
| `GET /webcam/?action=stream`    | aliases to our MJPEG stream                 |

Full Moonraker surface is large; we implement only the slicer-facing
subset for v1. Other endpoints can land as needed.

## Why not "upload to printer directly"

- The printer's agent has limited disk (/usr/data ~7 GiB is fine, but
  file management is a UI job we don't want on the LCD).
- Slicers expect the server to live outside the printer so multi-
  printer setups work.
- Our backend is the natural home: already auth'd, already handles
  jobs lifecycle, already does fan-out to the mobile app.

## Auth

- Slicer clients hit the backend on the LAN with an API key
  (`Authorization: Bearer <token>` header).
- Backend enforces API key for all non-GET endpoints.
- PrusaSlicer / Orca have fields for "Moonraker URL" and "API key" —
  same UX a Klipper user already has.

## TLS story

- On the LAN, backend serves HTTPS with either:
  - a user-owned CA (slicer imports the CA cert once), or
  - a Let's Encrypt cert for a `.local` or home-domain name resolved
    via DNS rebinding / mDNS + external-DNS, or
  - plain HTTP if the user accepts the LAN risk (not default).

We ship docs for all three; default dev experience uses the user-owned
CA option.

## What we lose vs. a native Anker Slicer

- The mobile phone QR-code pairing flow. Replaced by "copy API key
  into slicer" — one-time step.
- The AI print warnings surfaced in the slicer UI. Our backend can
  push them to the mobile app over the VPN instead.
