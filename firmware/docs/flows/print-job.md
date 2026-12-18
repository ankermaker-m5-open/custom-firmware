# Flow: print a job

```
┌──────────┐    POST /printer/upload       ┌──────────┐    WS: job.start     ┌──────────┐
│  slicer  │  ─────────────────────────► ─│ backend  │ ─────────────────► ─│  agent   │
│(PrusaSlc)│  gcode file (multipart)      │(Moonraker│  {gcode_ref,        │(printer) │
│          │  + print:true flag           │ compat)  │   layer_hints}      │          │
└──────────┘                              └────┬─────┘                     └────┬─────┘
    ▲                                           │                                 │
    │ response: job_id                          │                                 │
    │ 200 OK                                    │ stored to                       │ fetch gcode
    │                                           │ jobs/<job_id>.gcode             │ over WS or
    │                                           │                                 │ HTTP GET (TLS)
    │                                           │                                 │
    │                                           │                                 │ open file
    │                                           │                                 │ sink to
    │                                           │                                 │ /dev/ttyS5
    │                                           │                                 │
    │                                           │  WS: event.job_event    ◄──────│
    │                                           │  {z, layer, temps, ringbuf}     │
    │                                           │                                 │
    │                                           │  WS: job.complete         ◄─────│
    │   HTTP GET /jobs/<job_id>/status ─────────►│                                 │
    │                                           │                                 │
    ▼                                           │                                 │
                                                ▼                                 ▼
                                          Timelapse       Camera frame
                                          assembler       captures per-layer
                                          (bg task)       (from agent→WS)
```

## Steps in detail

1. **Slicer → backend (REST).** PrusaSlicer or Orca uploads the sliced
   G-code via the Moonraker-compatible `/server/files/upload` + `start`
   flow. Backend validates size/shape, writes to disk under
   `jobs/<id>.gcode`, enqueues.
2. **Backend → agent (WS).** Agent is already connected (established at
   boot). Backend calls `job.start` with `{gcode_ref}`
   (`../design/ws-protocol.md`).
3. **Agent fetches.** Agent HTTPS-GETs `gcode_ref` to local disk. The
   print starts once the first few MiB land
   (`../design/large-print-streaming.md`).
4. **Agent runs the "Marlin handshake"** (see `docs/marlin/anker-
   custom-mcodes.md` §Boot handshake) if not already active.
5. **Agent feeds G-code.** Line-by-line to `/dev/ttyS5` with `@...*CRC`
   wrapper. Respects Marlin's `+ringbuf:N,328,M` responses for flow
   control; backs off when ringbuf fills.
6. **Agent streams progress → backend via WS.** Includes current Z,
   layer (from `;LAYER:` G-code comments), temps (M105 cadence), job
   % by file offset.
7. **Camera capture** runs in parallel: either on every `;LAYER:`
   marker (per-layer timelapse) or on a timer (interval). Frames go to
   the backend over HTTPS, never the WS.
8. **Job complete.** Agent emits `event.job_event` with
   phase `complete`. Backend finalizes
   timelapse mp4 from stored frames, moves G-code to history, marks
   job done.

## Error paths

- **Marlin says "Error" / "err"**: agent pauses feed, forwards error,
  surfaces via WS → UI banner.
- **Thermal runaway / M112**: Marlin halts and its watchdog reboots it in
  about 2 s. Agent goes to `error` and reports fatal; backend marks the job
  failed. The user dismisses the error after the re-handshake.
- **Printer offline during print**: backend keeps the G-code; on agent
  reconnect, agent reports current state. Printing never depended on the
  backend link, so it just continues.
- **Agent crashes, or the printer reboots, mid-print**: resume or abort per
  `../design/state-machine.md` §Recovery. A Marlin reboot always aborts
  until power-loss recovery ships.

## What we do NOT do

- Slice on the backend. Slicer is a desktop tool.
- Treat the printer's G-code copy as the master. It stays on disk during the
  print so a crash can resume, then is deleted; the backend keeps the original.
- Expose anything printer-side to the public internet (see
  `docs/security/tls-and-vpn.md`).
