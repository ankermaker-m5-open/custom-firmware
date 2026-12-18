# How Anker prints large files

From disassembling the stock `maker_app_sample` (not stripped) on 2026-12-11.
Function names are Anker's. Not yet confirmed by watching a live print.

1. **Get the file onto eMMC.** Cloud, USB and desktop jobs land in folders on
   the data partition: `/usr/data/local/{model,cloudModel,pcmodel}`.
   `load_file_task` untars an archive (`.acode`) or `cp`s a `.gcode` into
   `/usr/data/local/tmpmodel`, then compares file sizes. No dedicated partition.
2. **Stream it as plain text.** `marlin_printer_loadfile` opens the file;
   `update_gcode_queue` reads **one line at a time** with `fgets` into a
   512-byte buffer. The file is never held in RAM.
3. **Small queue.** Lines go into a ring of 64 slots × 96 bytes, about 6 KiB.
4. **Read errors:** close, reopen, seek back to the saved offset, continue.
5. **Saved position.** `vc_print_update_breakpoint` appends a text record with
   the file offset and Z/E to `/usr/data/printer_record.txt`. On recovery it
   seeks to the offset and scans backwards for the last Z and E values.
   Prints that stopped before layer 6 are not offered for resume.
6. **Recovery motion:** set Z with `G92`, home with axis mask 3 (X and Y, not
   Z), restore E, temperature, speed and fan, then continue.
7. **Out of space:** refuses the job with "Not enough storage".

## Takeaways

- RAM use does not depend on file size. Neither does a partition save RAM.
- Plain text makes resume an exact, instant seek.
- Weak spots to improve: size-only file check, unbounded record file, two copies
  of the job while loading, 96-byte line limit.

## Related fact: `M3003`

The same app names the value it sends as `M3003 V%d` **`nozzle_threshold`**
(`marlin_set_nozzle_threshold`), and sends it at every start. This confirms on
production firmware that it is the nozzle probe threshold.
