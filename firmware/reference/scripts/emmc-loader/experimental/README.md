# Experimental SPL tools

Kept for reuse; not part of the normal flow.

| File | What it is | Status |
|---|---|---|
| `pyflash_dram.py` + `pyflash_dram_chunk.py` | eMMC writes through DRAM, 64 KiB per launch. Expected ~12× faster than `pyflash.py` | **Not proven.** DRAM uploads were seen to corrupt data (`FINDINGS.md` §6b). Never use without a full readback compare |
| `test_relaunch.py`, `test_relaunch_dram.py` | Show that several SPL launches per power-cycle work, and whether DRAM contents survive | Diagnostics |
| `serint.py` | Spams a key over UART during boot to look for a U-Boot prompt | No prompt was ever found; host→printer UART gets no response |
| `validate65.sh` | Logs one eMMC-init verdict per power-cycle | Diagnostics |
