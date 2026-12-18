#!/bin/bash
# Auto-looping SPL runner: run once per power cycle, no relaunch needed.
# Usage:  sudo STAGE=12 bash ~/pyloop.sh
# Then just power-cycle the printer (OFF ~10s, SHORT BOOT 1+2, ON) over and over.
# Each cycle: waits for USB vanish -> waits for USB appear -> runs pydump ->
#   writes dtout/run_NNN.out and copies to dtout/py.out (latest).
# pydump reads spl.bin fresh each run, so rebuilding the SPL between cycles is
# picked up automatically -- no need to restart this loop.
# Ctrl-C to stop.
O=${M5_OUT_DIR:-$HOME/dtout}; export M5_OUT_DIR=$O; mkdir -p $O
STAGE=${STAGE:-12}
LOG=$O/loop.out
echo "=== LOOP START $(date)  STAGE=$STAGE ===" | tee $LOG
N=0
while true; do
  N=$((N+1))
  echo ">>> RUN $N: POWER OFF (~10s). waiting for device to vanish... <<<" | tee -a $LOG
  for i in $(seq 1 6000); do lsusb | grep -qiE "a108:eaef" || break; sleep 0.1; done
  echo ">>> RUN $N: device gone. SHORT BOOT 1+2 and POWER ON (hold). waiting for device... <<<" | tee -a $LOG
  F=0; for i in $(seq 1 6000); do lsusb | grep -qiE "a108:eaef" && { F=1; break; }; sleep 0.1; done
  if [ $F -eq 0 ]; then
    echo "RUN $N: device never appeared (timed out waiting) -- looping" | tee -a $LOG
    continue
  fi
  echo "RUN $N: fresh device (poll $i); settle 1.5s" | tee -a $LOG; sleep 1.5
  RUNOUT=$O/run_$(printf %03d $N).out
  echo "=== RUN $N  $(date)  STAGE=$STAGE ===" > $RUNOUT
  STAGE=$STAGE python3 -u "$(dirname "$0")/pydump.py" 2>&1 | tee -a $RUNOUT
  cp -f $RUNOUT $O/py.out
  cat $RUNOUT >> $LOG
  # PHASE-2D sweep: auto-advance tier-B pin index after each run (decimal); 0x.. resets to 0
  CUR=$(cat $O/idx.txt 2>/dev/null || echo 0)
  case "$CUR" in 0x*|0X*) NEXT=0;; ''|*[!0-9]*) NEXT=0;; *) NEXT=$((CUR+1));; esac
  echo $NEXT > $O/idx.txt
  echo "=== next tier-B idx -> $NEXT ===" | tee -a $LOG
  chmod -R a+rw $O 2>/dev/null; chown -R "$(id -u):$(id -g)" $O 2>/dev/null
  echo "=== RUN $N DONE ($RUNOUT) -- power-cycle for next run, or Ctrl-C to stop ===" | tee -a $LOG
done
