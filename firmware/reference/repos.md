# Related repositories and your working folders

## Public repositories

| Repository | What it is |
|---|---|
| [`ankermaker-m5-open/custom-firmware`](https://github.com/ankermaker-m5-open/custom-firmware) | This project: the Go agent and LCD process (`firmware/`), the self-hosted backend (`backend/`), and the Marlin 2.1.3 port (`marlin/`) |
| [`ankermaker-m5-open/ankermake-m5-decoding`](https://github.com/ankermaker-m5-open/ankermake-m5-decoding) | The decoding side only: this `firmware/reference/` folder, the Marlin decode notes and the stock-firmware bug list |
| [`Ankermgmt/ankermake-m5-protocol`](https://github.com/Ankermgmt/ankermake-m5-protocol) | The community's protocol tools (`ankerctl`, libflagship, the STF specifications); several documents here started as copies of its `documentation/firmware/` and `specification/` files |

## Your own working folders (never committed)

| Folder | What goes in it | How to fill it |
|---|---|---|
| `$M5_RESEARCH` (default `~/m5-research`) | eMMC captures, recovery blobs, encrypted and decrypted firmware, logs | `captures-manifest.md` |
| `~/.m5-secrets/` | Keys extracted from your `config.img` | `scripts/populate-secrets.sh` |
| `~/.m5-env` | Device identity and paths, as environment variables | `scripts/populate-secrets.sh`, `scripts/secrets-env.md` |

Keep all three private: they hold your printer's identifiers and keys.

## Where the pieces meet

```
custom-firmware/firmware/api/jsonrpc.schema.json   ← WebSocket wire protocol
custom-firmware/firmware/api/openapi.yaml           ← HTTPS REST surface
```

The Go agent (`firmware/`) and the Python backend (`backend/`) both generate
their bindings from these two files (`../api/README.md`).
