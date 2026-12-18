# Print-file storage and the secret vault

**Decided 2026-12-11: B for print files, V1 for the vault.** V4 was judged
overkill. The other options are kept for the record.

## Print files

RAM and storage are separate limits. Linux has 72 MiB of RAM; the data
partition has about 6.7 GiB free. Any option that streams uses almost no RAM, so
the choice is about storage, flash wear and how well a print resumes.

Measured on a PC with a 465 MB, 16-million-line file, 256 KiB read buffer. The
RAM figures should carry over; the printer's CPU is far slower.

| | RAM, whole process | Jump to 90% for resume | Size on eMMC |
|---|---|---|---|
| Plain file | 2.4 MB | under 0.1 ms | 465 MB |
| gzip | 3.4 MB | 1.7 s (much longer on the printer) | 206 MB |

| Option | For | Against |
|---|---|---|
| **A. Like Anker:** plain file in a folder | Proven on this hardware, exact resume | Anker's version checks only the size and keeps two copies |
| **B. Improved A (CHOSEN):** send compressed, unpack while downloading, store plain | All of A, smaller transfer, one copy, checksum verified | Uses full file size on eMMC |
| **C. Keep it gzipped** (the earlier design) | Half the eMMC space or less | Slow resume, or extra index files to make it fast |
| **D. Rolling window:** fetch pieces from the backend during the print | Almost no eMMC use | A Wi-Fi or server outage stops the print |

Details of B:
- Folder on the existing data partition. No repartitioning.
- Before starting: require file size + 10% + 512 MiB free, else refuse clearly.
- SHA-256 checked as it unpacks; a mismatch stops the job.
- Start printing once the first few MiB are on disk.
- 256 KiB read buffer, so a slow flash write never starves Marlin.
- Save position at each layer change and at most every few seconds: one small
  file, replaced atomically. The data partition is mounted `sync`, so frequent
  writes are slow and wear the flash.
- Delete after the print; the backend keeps the original.

## Secret vault

What is stored: backend token, Wi-Fi password, Tailscale key.

**Honest limit:** the printer has no secure chip we can use, and it must unlock
the vault by itself at boot. So every option protects a *copied* file, backup or
eMMC image. None protects against someone who already has root on the printer.

| Option | Extra space | For | Against |
|---|---|---|---|
| **V1. Vault inside `m5-agent` (CHOSEN):** one AES-256-GCM file, key derived from the SoC `CHIP_ID` eFuse + eMMC ID + a random salt | **0 bytes measured**: TLS already brings in the same crypto | Smallest and simplest; copied file is useless elsewhere | Agent holds the key code |
| V2. Separate `m5-keyring` daemon over D-Bus (the earlier design) | at least 2.75 MB, plus D-Bus | Other programs could use it | Same protection as V1 for more space; starts before the agent but needs the agent to read the STM32 ID |
| V3. V1 plus an unlock PIN typed at each boot | 0 | Protects even a stolen board | No unattended restart after a power cut |
| V4. V1 plus keep less on the printer: one-time Tailscale key deleted after joining | 0 | Less to steal | Rejoining needs a new key |

`CHIP_ID` is only ever read; writing an eFuse is
permanent. To check on hardware: that `CHIP_ID` is non-empty and unique.
Replacing the SoC board or eMMC means pairing the printer again.

### V1 details

- File: `/etc/m5-agent/vault.sealed`, mode 0600, replaced atomically.
- Format: version byte, 32-byte random salt, 12-byte nonce, then AES-256-GCM over
  a small JSON map. A fresh nonce every write; the header is authenticated.
- Key: `HKDF-SHA256(CHIP_ID ‖ eMMC CID, salt, "m5-vault v1")`. Refuse to seal if
  either ID is empty or all zeros.
- Code: `internal/adapters/vault/`. Secrets are never logged or returned by
  `config.get`.
- If it cannot be opened, the agent starts unpaired and asks for pairing; it
  never deletes the file by itself.
