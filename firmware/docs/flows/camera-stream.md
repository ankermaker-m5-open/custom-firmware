# Flow: camera stream + still capture

The M5 has an OV/SC301 MIPI sensor exposed as `/dev/video0` by the
`sensor_sc301_mipi` kernel module. We never touch Anker's camera
daemon; V4L2 is the full API.

```
┌──────────┐          ┌──────────────────────────────────┐          ┌──────────┐
│  agent   │          │ backend                           │          │ consumer │
│          │          │                                   │          │(browser,│
│ V4L2     │          │ /api/v1/camera/<sn>/mjpeg         │          │ iOS app, │
│ capture  │          │   streams multipart/mjpeg         │          │ slicer)  │
│          │          │                                   │          │          │
│ ┌──────┐ │          │ ┌──────────────┐  per-client fan  │          │          │
│ │muxer │─┼─HTTPS───►│ │ broker memory│──────out──────── │─────────►│          │
│ └──────┘ │   push   │ └──────────────┘                  │          │          │
│          │          │                                   │          │          │
│  JPEG@   │          │ /api/v1/camera/<sn>/still         │          │          │
│  N fps   │          │   returns one JPEG                │          │          │
│          │          │                                   │          │          │
└──────────┘          └──────────────────────────────────┘          └──────────┘
```

## Modes

- **Live stream (MJPEG):** multipart/x-mixed-replace at ~5 fps default,
  configurable up to ~15 fps. Browsers display it natively in an
  `<img>` tag.
- **Still capture (JPEG):** on demand; one-shot.
- **Timelapse frame grab:** agent-initiated on `;LAYER:` marker or
  interval timer; sent to the backend over HTTPS.

## Consumers

| Consumer         | URL                                      |
|------------------|------------------------------------------|
| Fluidd/Mainsail  | `http://<backend>/webcam/?action=stream` (Moonraker-compat alias) |
| Our iOS app      | `https://<backend>/api/v1/camera/<sn>/mjpeg` |
| Slicer previews  | same — most slicers accept any MJPEG URL |

## Why MJPEG, not WebRTC

- Zero plugins; works in every browser.
- No STUN/TURN; stays on the LAN or over the VPN.
- Latency is "good enough" for a 3D printer status feed (~200 ms
  typical). WebRTC is overkill.

## What we skip from Anker

- Anker's `h264_server` (confirmed earlier in `/etc/init.d/S16h264_server`).
  H.264 encoding is nice for bandwidth but adds a lot of complexity and
  a dependency on the Ingenic hardware encoder. MJPEG off a V4L2 node
  is one `io.Copy` in Go.
- Anker's AI detector and `turbo_jpeg_encode_encrypt_store`. No
  encryption at this layer; TLS is at the transport.

## Future (Phase 2+)

- Toggle to H.264 via Ingenic's `/dev/ingenic_venc` if bandwidth
  matters, with an `<video>` tag + HLS on the backend.
- On-device JPEG → tiny classifier (tflite-micro) for spaghetti
  detection. Classifier output pushed as an event on the WS.
