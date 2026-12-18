#!/bin/bash
# Run patch65 once per USB re-enumeration and log a one-line verdict.
# Power-cycle the board into download mode between runs; Ctrl-C to stop.
O=${M5_OUT_DIR:-$HOME/dtout}; LOG=$O/validate65.log
: > "$LOG"
present() { lsusb | grep -qi a108; }
echo "[validate65] waiting for power-cycles; results -> $LOG" | tee -a "$LOG"
run=0
seen=0
while true; do
    if present; then
        if [ "$seen" = 0 ]; then
            seen=1
            run=$((run+1))
            sleep 1   # let enumeration settle
            out=$(STAGE=12 POLL_S=170 python3 -I -u "$(dirname "$0")/../pydump.py" 2>&1)
            m1=$(echo "$out" | grep -oE 'm1=0x[0-9a-f]+' | head -1)
            j1=$(echo "$out" | grep -oE 'j1=0x[0-9a-f]+' | head -1)
            j2=$(echo "$out" | grep -oE 'j2=0x[0-9a-f]+' | head -1)
            blk=$(echo "$out" | grep -oE '\[blk0\] first 32: [0-9a-f]+' | head -1)
            sig="?"
            if [ -f "$O/block0.bin" ]; then
                s=$(xxd -s 510 -l 2 -p "$O/block0.bin" 2>/dev/null)
                [ "$s" = "55aa" ] && sig="MBR-55aa-OK" || sig="sig=$s"
            fi
            ready="NO"
            echo "$m1" | grep -qiE '0x5a010001' && ready="READY"
            echo "[run $run] $ready  $m1 $j1 $j2  $sig" | tee -a "$LOG"
            echo "---- full pydump run $run ----" >> "$LOG"
            echo "$out" >> "$LOG"
        fi
    else
        seen=0
    fi
    sleep 1
done
