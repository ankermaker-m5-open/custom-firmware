# AnkerMake M5 custom firmware

A full replacement for the M5's Linux-side firmware, plus the self-hosted
backend it talks to.

| Folder | What it is |
|---|---|
| [`firmware/`](firmware/README.md) | Go agent, design docs, API contract, and the reverse-engineering reference |
| [`backend/`](backend/README.md) | Python (FastAPI) backend |

- Rebuild from a stock printer: [`firmware/reference/REBUILD.md`](firmware/reference/REBUILD.md)
- Current status and next step: [`firmware/TO-DO.md`](firmware/TO-DO.md)

Serial numbers, keys and addresses here are placeholders. Real values belong in
`~/.m5-env` and `~/.m5-secrets/`, never in this folder.

## Licence

GPL-3.0-or-later; see [`LICENSE`](LICENSE). Files that carry their own notice
(Marlin, Anker's GPL Marlin changes, Ingenic's u-boot SPL under GPL-2.0-or-later)
keep it.
