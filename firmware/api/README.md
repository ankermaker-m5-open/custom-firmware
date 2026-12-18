# API — shared contract

Source-of-truth for every wire message between the agent, backend, and
apps. Two files; two protocols.

| File | Protocol | Transport | Consumed by |
|---|---|---|---|
| `jsonrpc.schema.json` | JSON-RPC 2.0 | WSS (`/api/v1/agent`, `/api/v1/app`) | agent (Go) + backend (Python) + apps |
| `openapi.yaml`        | REST | HTTPS (`/api/v1/*`)                   | backend (Python) + apps + CI/ops tools |

These files are canonical. Backend and agent code **never redefine
types locally** — they generate from these. If the schema and the
code disagree, the schema is right.

## What's in `jsonrpc.schema.json`

- JSON-RPC 2.0 envelope (Request / Response / Notification / Error)
- 28 request methods with full params + result schemas
- 7 notification types (`event.*`)
- 15 error codes (standard + domain)
- 12 shared data types (`State`, `Severity`, `Position`,
  `Temperatures`, `JobSnapshot`, `FaultSnapshot`, `TelemetrySnapshot`,
  etc.)

Draft 2020-12 JSON Schema. Validates clean against the official
meta-schema.

## What's in `openapi.yaml`

- 15 REST paths covering: health, printer list, event history,
  camera (mjpeg + still), G-code upload/download, timelapse download,
  OTA bundle upload/download, device registration for push.
- Bearer auth across all non-health endpoints.
- 9 schema components (duplicated minimal set from the JSON-RPC
  types; future work may extract shared types into
  `types.schema.json` and have both files reference it).

OpenAPI 3.1 — validates in Swagger UI, Redoc, and spectral-cli.

## Codegen

### Go (agent + any Go clients)

```bash
# From the repo root
make gen-go
# or manually:
go run github.com/atombender/go-jsonschema@latest \
  --package m5rpc \
  --output pkg/m5rpc/jsonrpc_gen.go \
  api/jsonrpc.schema.json

go run github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen@latest \
  -package m5rpc \
  -generate types,client \
  -o pkg/m5rpc/openapi_gen.go \
  api/openapi.yaml
```

Produces `pkg/m5rpc/`:
- `jsonrpc_gen.go` — structs + marshalers for every method/notification/type
- `openapi_gen.go` — typed REST client + request/response structs

Both regenerated on every CI run; a diff that modifies these files
fails the build (they are regenerated, not hand-edited).

### Python (backend)

```bash
# From the backend repo (ankermake-m5-backend/)
make gen-python
# or manually:
datamodel-codegen \
  --input ../firmware/api/jsonrpc.schema.json \
  --input-file-type jsonschema \
  --output backend/hub/schema.py \
  --target-python-version 3.12 \
  --output-model-type pydantic_v2.BaseModel

datamodel-codegen \
  --input ../firmware/api/openapi.yaml \
  --input-file-type openapi \
  --output backend/media/schema.py \
  --target-python-version 3.12 \
  --output-model-type pydantic_v2.BaseModel
```

Produces pydantic v2 models the backend imports directly. Request /
notification validation becomes a one-liner:

```python
from backend.hub.schema import MethodsJobStartParams
params = MethodsJobStartParams.model_validate(msg.get("params"))
```

### Swift (iOS app, Phase 2+)

For iOS we'll use `swift-openapi-generator` (official Apple tooling):

```bash
# From the iOS app repo
swift package plugin --allow-writing-to-package-directory \
  generate-code-from-openapi \
  Sources/M5RPC/openapi.yaml
```

JSON-RPC types are generated separately via a small Swift script
driven off the same JSON Schema (there's no official Swift
JSON-Schema → Codable tool yet; we'll ship a 50-line shim).

## Rules of change

1. **`api/*` is modified in `custom-firmware/firmware` only.** Backend
   and apps never fork these files — they regenerate.
2. **Additive changes within v1** are safe without a version bump:
   - New methods or notifications
   - New optional fields on existing types
   - New error codes in a reserved range (-32010 .. -32019)
3. **Breaking changes** (field renamed, required field added, enum
   value removed, method removed) bump the WS subprotocol from
   `m5-agent-rpc.v1` to `.v2`, and the OpenAPI version to `2.0.0`.
4. **PRs that change `api/*`** must include updated generated code in
   the same commit (or CI will fail the generated-file diff check).

## Validation in CI

Three gates, all required:

1. **Schema structural validity.** Draft 2020-12 meta-schema
   validation for `jsonrpc.schema.json`; OpenAPI 3.1 structural
   validation for `openapi.yaml`.
2. **Ref integrity.** Every `$ref` in both files must resolve
   (script in `scripts/validate-api.py`).
3. **Codegen drift.** `make gen-go && git diff --exit-code pkg/m5rpc/`
   — if the committed generated files don't match the source, CI
   fails.

## Sanity: what each method looks like end-to-end

Example trace, `job.start`:

```
┌─ user hits "Print" in app
▼
app sends over /api/v1/app WSS:
  {"jsonrpc":"2.0","id":17,"method":"job.start",
   "params":{"gcode_ref":"https://backend/api/v1/jobs/j_abc/gcode"}}
                        ▲
                        │ validated client-side against
                        │ MethodsJobStartParams (Swift) / codegen
                        │ Go struct (Go) / pydantic (Python)
▼
backend hub validates against
  jsonrpc.schema.json#/$defs/methods/job.start/params
▼
backend hub forwards on /api/v1/agent WSS (agent-direction)
▼
agent validates against the same schema (its own Go struct)
▼
agent state.Machine.Transition(StartJob{...})
  ... state → heating
▼
agent reply:
  {"jsonrpc":"2.0","id":17,
   "result":{"job_id":"j_abc","accepted_at":"2026-12-09T13:37:40Z"}}
▼
backend routes reply back to app WS connection (same id=17)
▼
app receives result, closes the pending-call promise
```

Three processes. One schema. No hand-rolled JSON parsing anywhere
except in the ends of the pipe (`sourcegraph/jsonrpc2` in Go,
fastapi in Python).

## Open questions

1. **Should `openapi.yaml` `$ref` into `jsonrpc.schema.json`?**
   OpenAPI 3.1 supports external JSON Schema refs; we chose to
   duplicate shared types in v1 so each file is self-contained for
   tooling. Promote to an external `types.schema.json` if the
   duplication cost grows.
2. **Should we add AsyncAPI** for the WS surface as a human-readable
   doc generator? AsyncAPI consumes JSON Schema natively; a separate
   `asyncapi.yaml` wouldn't duplicate; it'd just reference. Nice to
   have, not v1.

## Version

- `jsonrpc.schema.json`: locked at `m5-agent-rpc.v1` (subprotocol
  string on the WS upgrade). Semver on the schema itself starts at
  `1.0.0`.
- `openapi.yaml`: `info.version: 1.0.0`.
- Both bumped together on any breaking change.
