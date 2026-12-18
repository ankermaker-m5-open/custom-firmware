# M5 reassembly procedure

Reverse of `teardown-and-uart-console.md`. Reassemble the Linux PCB
back into the head/touchscreen module and the head module back into
the printer, after whatever rooting or firmware work you did.

> **Do all of this with the printer unplugged from the wall.**
> Battery backup, residual caps, static — power-off first.

This doc assumes you followed `teardown-and-uart-console.md`
end-to-end. If you only partially disassembled, skip steps that
don't apply.

---

## 0. Before you close anything up: mod-removal checklist

Things that MUST come off/out before reassembly, or the printer will
misbehave on boot:

- [ ] **BOOT pads: only a 1+2 bridge may stay.** A permanent 1+2 bridge boots
      Linux normally and is recommended. Remove anything touching land 3.
- [ ] **UART TX/RX/GND wires removed** (if soldered, un-solder; if
      test hooks/pogo pins, lift them). Wires routed out through a
      case gap may pinch or pull during close-up and short something
      unexpected.
- [ ] **No stray flux, solder balls, metal shavings** on the Linux
      PCB. Inspect under light; brush off with ESD-safe tool.
- [ ] **Any temporary mods are persistent** — you've written your
      modified rootfs and flipped the ota pointer, or you've written
      your changes to `/usr/config` (ext4 rw, survives). Nothing is
      still on `/tmp` expecting to be reapplied.

Optional before closing:
- Install a small 3-pin header (TX/RX/GND) or inline connector into
  the UART cavity for future serial debug access without re-opening
  the case. Totally optional; the plain pads can be re-soldered later.

---

## 1. Pre-flight test: boot while the Linux PCB is still accessible

Do this before you re-stack anything. Easier to retry fixes with the
board exposed.

1. Plug the mains back in (do NOT close the case yet).
2. Power on the printer.
3. Within ~60 s, verify over USB-C:
   ```
   lsusb | grep -E 'a108:eaef|18d1:d002'
   ```
   - `18d1:d002` = Google / composite-demo = **ADB gadget up, success**.
   - `a108:eaef` = Ingenic USB BOOT DEVICE = it entered download mode.
     Power off, **wait for the fans to stop plus ~2 s**, retry. If it
     persists, check nothing touches BOOT land 3.
   - Nothing = printer is trying to boot but USB isn't coming up.
     If you still have UART soldered, watch 3 Mbaud for errors. If
     not, consult `$M5_RESEARCH/unmodified-backup/README.md`
     — worst case flip the ota pointer back to `kernel2` and recover.
4. Full smoke test over ADB if you have adb installed:
   ```
   distrobox enter m5dev -- adb shell id
   ```
   Should print `uid=0(root) gid=0(root)`.

Only once this passes cleanly: power off and start physical
reassembly.

---

## 2. Reassemble the head/touchscreen module

Working in reverse of teardown step 2.

1. Seat the Linux PCB in its original orientation. Make sure no
   wires are kinked under it, and the standoffs/screw bosses line
   up. Hand-tighten each screw 1–2 turns, then cross-tighten so the
   board seats evenly (don't fully torque one corner first).
2. Reconnect the ribbon cables you lifted:
   - **Display ribbon** — check for ZIF latch open before inserting,
     insert evenly, then close the latch. Pull-test lightly.
   - **Camera ribbon** — same.
   - **Touchscreen ribbon**, if separate.
   - **Any mainboard ↔ Linux PCB link** (USB-C internal cable, if
     applicable on your variant).
3. Verify cable routing: ribbons should lie flat, not pinched by
   standoffs or screw bosses, not stretched across sharp edges.
4. Match screw lengths to the photos you took during teardown — the
   wrong-length screw in the wrong hole can short to the PCB.
5. Reattach the head module's back cover. Snap in clips before
   driving screws. If any clip fights you, STOP and recheck a
   ribbon isn't in the way.

---

## 3. Head module back into the printer

If you removed the whole head to work on it:
1. Re-route any wiring harnesses back through their channels — these
   will be the motor, hotend, and extruder leads. They should sit
   in the strain-relief clips exactly as they did before (photos).
2. Reattach the head to the X-axis carriage. Hand-tighten screws,
   then torque in a star pattern.
3. Reconnect the belt tensioner / pulley if you removed either.
4. Reconnect any hotend / part-cooling fan cables.
5. Verify the head moves freely on the X-axis by hand — no snagging,
   no cable in the way of motion.

---

## 4. Covers, feet, bezel

Reverse of teardown step 2's outermost layer:
- Snap-fit covers before screw-fit ones.
- Re-apply any screws under rubber feet / stickers that you removed.
- Press stickers back if they still hold; replace with new ones if
  they don't.

---

## 5. Smoke test (full)

1. Plug mains in, power on.
2. Watch the LCD — should boot to the stock UI (same splash + home
   screen behavior as before mods; ADB is invisible to the user).
3. From the host:
   ```
   distrobox enter m5dev -- adb devices
   ```
   Should still show `ingenic,x2000_module_base device`.
4. Preheat / level test — print a short test (10 x 10 square or
   calibration pattern) to confirm motion + heat are fine. If this
   doesn't work, the issue is almost certainly a disconnected
   ribbon from reassembly — NOT the firmware mod. Open and retrace.
5. Verify Marlin connectivity:
   ```
   distrobox enter m5dev -- adb shell 'ls -la /proc/1016/fd/5'
   ```
   Should show `/dev/ttyS5`. If you rerun the Phase-4 strace now, you
   should see real Marlin traffic (temperature polls, status reports).

If smoke test passes, you're done.

---

## 6. If something fails after reassembly

- **Printer boots but LCD is dark**: display ribbon not seated. Open,
  reseat ZIF.
- **LCD on but app doesn't launch, printer "boots" but stays on splash**:
  ADB is still up (check `lsusb`) — look at `adb shell tail /usr/data/log/maker_app_daemon.log`
  for restart loops. Often a cable to the mainboard that carries
  dbus / the maker_app_shell IPC.
- **ADB is `a108:eaef`, not `18d1:d002`**: it entered download mode. Do a
  full power-off (fans stopped plus ~2 s) and retry before opening it.
- **Nothing on USB at all, fans spin**: recovery via
  `unmodified-backup/revert_to_factory.sh` isn't reachable (needs
  adb). Fall back to UART (re-solder if needed) or SPL/USB-download
  mode (re-short BOOT pads temporarily). Flash the pristine ota
  pointer and the printer boots stock.

In every "it won't boot" case, the `unmodified-backup/` folder has
what you need. Read its README before you panic.

---

## 7. Teardown-to-reassembly mapping

For quick cross-reference:

| Teardown step | Reassembly step |
|---|---|
| §2 reach Linux PCB | §2 reassemble head module (reverse) |
| §3 find UART pads | §0 checklist — remove UART wires |
| §4 wire adapter | §0 checklist — disconnect adapter |
| §5 capture boot log | §1 pre-flight test (watch adb enum / UART if still wired) |
| §6 get a prompt | n/a (one-time) |
| §7 dump flash | n/a (artifacts live in `captures/`) |
| §8 recovery path | §6 troubleshooting + `unmodified-backup/` |
| §9 STM32 base board | n/a if only touched Linux PCB; otherwise reseat its ribbon too |

---

## 8. Post-reassembly — what to document / commit

- Update your working-log with: date, which mods are active (patched
  upgrade_app + S90usb + /adb_keys + ota flipped to kernel), state of
  the active slot (pristine), state of the inactive slot (modified).
- Confirm `unmodified-backup/SHA256SUMS -c` still passes.
- Note any new findings from the smoke test (extra Marlin chatter,
  LCD quirks, etc.) for Phase 4+.
