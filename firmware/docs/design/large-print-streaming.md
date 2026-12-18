# Large-print streaming — how we print files larger than physical memory

> **Changed 2026-12-11:** there is **no dedicated jobs partition**. Jobs live in
> a folder on the existing data partition with a free-space check, and the file
> is **stored plain**: sent compressed, unpacked and checksummed while
> downloading (option B in `storage-and-vault-options.md`). The gzip-on-disk,
> indexed-gzip and `gcode.gz` parts below are superseded; the layer index stays.
> How Anker does it: `../../reference/anker-print-streaming.md`.

The M5's Linux side has **72 MiB of usable RAM** (128 MiB fitted, 28 MiB
reserved for the camera) and a **~8 GiB eMMC**. A
single G-code file for a detailed, tall print can run **100+ MiB**.
Loading the full file into RAM is not an option; the agent would OOM
before it got to layer 10.

This doc defines how the agent handles G-code files of **arbitrary
size** — from a few MiB up to the free space on the data
partition (about 6.7 GiB).

## Design goals

1. **Upper bound on job size** is free eMMC space, not RAM. Target: support at least **2 GiB** per job.
2. **Steady-state RAM use per job is bounded + small** (<20 MiB
   for all per-job state including the streaming window).
3. **Backend holds the canonical copy** of every uploaded G-code,
   so the printer-side file can be deleted after the print finishes
   (eMMC reclaim).
4. **Resumable after agent crash** — the Marlin side keeps
   executing its ringbuf for ~5-10 seconds of G-code; the agent must
   know where in the file it was so it can resume from the correct
   line.
5. **Progress-reportable without rescanning the file** — the agent
   emits `event.job_event` with byte offset + layer # at reasonable
   intervals without re-reading the whole file.

## File lifecycle

```
┌─────────────────────────────────────────────────────────────────┐
│  slicer uploads via POST /api/v1/jobs/upload (HTTPS)            │
│                                                                 │
│  backend stores at:                                             │
│      jobs/<job_id>/gcode.gz        ← compressed on disk         │
│      jobs/<job_id>/index.sqlite    ← pre-computed layer map     │
└─────────────────────────────────────────────────────────────────┘
                              │
                              │ 1) user hits "Print"
                              │ 2) app sends job.start over WSS
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  agent receives job.start { gcode_ref, ... }                    │
│  agent fetches gcode_ref via HTTPS, streams it to:              │
│      /var/lib/m5-agent/jobs/<job_id>/gcode.gz                   │
│                                                                 │
│  download runs concurrently with print START — doesn't block.   │
│  print START only needs the first few MiB of layers.            │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  agent opens the on-disk gzip + streams it line-by-line through │
│  the Marlin driver's ringbuf. Window on disk; not in RAM.       │
└─────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│  print completes → agent emits event.job_event phase=complete   │
│  agent deletes /var/lib/m5-agent/jobs/<job_id>/*                │
│  backend retains the file until the user deletes the job        │
└─────────────────────────────────────────────────────────────────┘
```

## Storage layout

### Backend side (long-term)

```
<backend_data>/jobs/<job_id>/
├── gcode.gz            # the uploaded file, gzip-compressed
├── sha256              # of the uncompressed content
├── index.sqlite        # byte_offset → layer_num mapping (optional but recommended)
├── meta.json           # filename, upload time, filament profile, est. duration
├── thumbnail.png       # rendered slicer thumbnail (first ~frame of toolpath)
└── events.ndjson       # all event.job_event records for this job (audit trail)
```

G-code files compress to ~15-25% of original with gzip. A 100 MiB
plaintext becomes ~20 MiB on disk. The agent stores the same
compressed form, so the printer-side footprint is similarly bounded.

### Printer side (ephemeral)

```
/var/lib/m5-agent/jobs/<job_id>/
├── gcode.gz            # same compressed bytes we got from the backend
├── state.json          # current byte offset, last confirmed cmd, layer
└── snapshots/<n>.jpg   # timelapse frames, if enabled
```

**Job folder:** `/var/lib/m5-agent/jobs/` on the existing data partition. Refuse
a job unless there is room for it plus 10% plus 512 MiB.

Reclaim on job complete (default) or on an LRU eviction policy when
disk is >80% full (configurable; keep last N completed jobs).

## The streaming engine

```go
// internal/adapters/marlin/stream.go — sketch

type JobStreamer struct {
    file      *os.File         // open on gcode.gz
    gz        *gzip.Reader     // streaming decompress
    scanner   *bufio.Scanner   // line-by-line read
    marlin    ports.MarlinPort
    state     *JobState        // persisted every N lines
    log       *slog.Logger
}

// RAM footprint: scanner buffer (default 64 KiB, cap at 1 MiB for
// safety) + gzip window (32 KiB) + a few line-sized buffers. ~2 MiB
// absolute ceiling per streamer.

func (s *JobStreamer) Run(ctx context.Context) error {
    for s.scanner.Scan() {
        if ctx.Err() != nil { return ctx.Err() }
        line := s.scanner.Bytes()
        if skipLine(line) { continue }        // comments, empty
        if err := s.marlin.SendBlocking(ctx, line); err != nil {
            return s.handleSendErr(err)
        }
        s.state.LastByteOffset = s.filePos()  // via tell
        s.state.LineCount++
        if s.state.LineCount % 500 == 0 {
            s.persistState()                  // atomic write
            s.emitProgress()
        }
    }
    return s.scanner.Err()
}
```

**Backpressure:** `marlin.SendBlocking` blocks on `+ringbuf` until
the Marlin board has room. The streamer naturally paces with the
printer — it doesn't need to prefetch or buffer ahead.

**Memory ceiling:** ~2 MiB per active streamer (and we only ever
run one at a time). The whole agent's steady-state RAM budget for
jobs is <5 MiB regardless of file size.

## Resumability — crash recovery

The resume/abort rules are in `state-machine.md` §Recovery. When the agent crashes
mid-print, the supervisor restarts it within 2 seconds. On restart,
the agent reads `state.json`:

```json
{
  "job_id": "job_abc",
  "phase": "printing",
  "byte_offset": 73_418_219,
  "line_count": 2_304_180,
  "layer": 182,
  "started_at": "2026-12-10T13:00:00Z",
  "last_confirmed_cmd_crc": 48123
}
```

The agent then:
1. Opens the same `gcode.gz` file
2. `gzip.Seek` to `byte_offset` (gzip is only seekable in whole-
   member chunks, but see "indexed gzip" below for faster seeks)
3. Validates alignment by re-reading the next line and confirming
   it matches what Marlin reports it last executed
4. If mismatch, backs up to the previous layer boundary (via the
   layer index) and resumes from there
5. Re-emits `event.job_event phase=resumed`

The Marlin board's own ringbuf continues executing during the
agent's ~1-2s downtime, so the print may get a tiny scar at the
resumption point — but doesn't fail.

### Indexed gzip for faster seeks

Plain gzip is not random-accessible; a `Seek` to byte offset N
requires decompressing from the start. For large files, this makes
resume slow (10-30 seconds for a 100 MiB file at the 90% mark).

The optimization:

1. At upload time (backend side), gzip the file with periodic sync
   points (`DEFLATE` Z_FULL_FLUSH markers) every few MiB.
2. Store the sync-point offsets in `index.sqlite` alongside the
   layer map.
3. On resume, seek to the nearest sync point before the target
   offset, decompress forward from there. Bounded cost.

`klauspost/pgzip` + a small index file buys us O(log N) resume at
the cost of a few KiB of index per file. Worth it for jobs > 50 MiB.

## Layer index

Optional but highly recommended: pre-compute a byte-offset → layer
mapping at upload time so progress reporting + "pause at layer N" +
"resume from last layer boundary" don't require rescanning.

```
backend upload pipeline:
  1. receive multipart file
  2. decompress + scan for ";LAYER:" markers or Prusa's ";LAYER_CHANGE"
  3. for each layer: record (layer_num, byte_offset)
  4. gzip the file + write sync-point offsets
  5. commit index.sqlite with:
       CREATE TABLE layers  (n INTEGER PRIMARY KEY, offset INTEGER NOT NULL);
       CREATE TABLE sync_points (offset_compressed INTEGER PRIMARY KEY,
                                 offset_uncompressed INTEGER NOT NULL);
```

Agent downloads `index.sqlite` alongside `gcode.gz` on `job.start`.

Added value:
- `job.get` returns layer # instantly without re-scanning.
- `job.babystep` can be scheduled "at next layer change" by watching
  the offset against the index.
- `job.pause_at_layer` becomes a trivial offset lookup.

Index size: ~16 bytes/layer (one int for number, one for offset).
A 2000-layer print = ~32 KiB. Negligible.

## Timelapse interaction

Timelapse frames captured per-layer interact with streaming:

- Agent watches for `;TIMELAPSE_FRAME` markers (injected by the
  slicer post-processor — see `../flows/timelapse.md`).
- On each marker, agent captures a still from `/dev/video0` and
  writes it to `jobs/<job_id>/snapshots/<n>.jpg`.
- JPEG size ~200-400 KiB each; a 5-hour print with 1 frame per
  layer at 500 layers = ~200 MiB snapshots.
- The printer only spools snapshots: each is uploaded to the backend
  and then deleted locally. The backend builds the MP4
  (`../flows/timelapse.md`).

Rough space needs:
- 1 queued job's gcode.gz        ~ 100 MiB (upper bound)
- current job's gcode.gz          ~ 100 MiB
- current job's snapshots          ~ 300 MiB
- last complete job's snapshots (pending upload) ~ 300 MiB

Much of this is conservative — typical prints use far less.

## What this costs us (uncertainty)

| Concern | Risk level | Mitigation |
|---|---|---|
| eMMC wear from constant job writes | low-medium | The data partition uses ext4, which wear-levels. Compared to Anker's stock (which writes rolling encrypted logs continuously), our write volume is lower. |
| Gzip decompression CPU on the MIPS SoC | low | Measured: `gzip -d` at ~15 MB/s on the X2000. Marlin accepts commands at ~5-10 KB/s. CPU not a bottleneck. |
| Simultaneous download + print bandwidth | medium | Backend serves gcode at line-rate; we're downloading <1 MB/s during print (ahead of Marlin's consumption). First few MiB must land before print starts (blocking); rest is background. |
| State.json atomic-write failures | low | Standard write-rename pattern; worst case we re-emit a few hundred already-sent lines on next recovery. |
| Disk full during timelapse capture | medium | Agent watches free space on the data partition; stops capturing (not the print) at 95% full, emits a `warning` event. |

## Agent-side RAM budget verification

```
m5-agent steady-state RAM claim: <20 MiB per job
  - gcode.gz file handle              ~0
  - bufio.Scanner buffer               ~64 KiB
  - gzip.Reader internal state         ~64 KiB
  - job.state cached in agent          ~1 KiB
  - send-queue channel (16 slots × 200B)   ~3 KiB
  - Marlin driver per-job state        ~1 KiB
  ──────────────────────────────────────────
  TOTAL                                ~130 KiB

Plus fixed agent overhead (Marlin driver, WS client, logger,
state machine): ~15 MiB.
Plus LCD IPC server: ~1 MiB.

Agent grand total: ~17 MiB, out of 72 MiB usable.
```

With Anker's app running, 47 MiB of the 72 MiB was still available. Budget the
agent, LCD and camera buffers against that, not against 128 MiB.

## What's NOT in scope (Phase 1)

- Cloud slicing (cloud → gcode) — that's a slicer concern, not a
  printer agent concern.
- Partial-file retries if the backend download fails mid-stream —
  v1 just fails the job and lets the user retry from the UI.
- Real-time live-editing of the gcode while printing — not a
  feature we want to encourage.
- Pre-processing (speed scaling, retraction tuning) at the agent —
  done in the slicer.

## TO-DO reference

This design belongs to TO-DO Phase 2 (print pipeline implementation),
alongside the Marlin driver work (item #8). Once scaffolded, the
first concrete deliverables are:

1. `internal/adapters/marlin/stream.go` — the streamer type
2. `internal/adapters/storage/jobs.go` — job directory management
3. `backend/jobs/` — upload handler, index builder, gzip sync points
4. Integration test with a synthetic 500 MiB gcode file + the
   Marlin simulator

## Version

v1 — 2026-12-10.
