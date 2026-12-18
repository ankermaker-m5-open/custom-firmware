# firmware-images — rebuilt rootfs + patch sources

The modified rootfs images we built from stock + flashed to the
printer, plus the patch sources needed to rebuild them from scratch
on any similar M5.

**No binary images in this directory.** The actual 62 MiB `.img`
build outputs stay at `$M5_RESEARCH/firmware/{modified,pristine}/`
because:
- Each build has a specific ADB public key baked in (one of the
  patches; private material tied to a host machine).
- The build output size (62 MiB × 3 version copies) would bloat the
  `custom-firmware/firmware` tree pointlessly.
- Rebuilding is cheap given the patch sources + the pristine
  `rootfs2.img` capture (which lives in the reference captures).

What IS here is **everything you need to reproduce the build**:
documentation + patch files + the ADB-keypair generator script.

## File map

| File | What it is |
|---|---|
| `pristine-README.md`            | Describes the byte-perfect pristine captures (what bytes live at which eMMC LBA, their sha256s). Copy of `ankermake-m5/firmware/pristine/README.md`. |
| `modified-README.md`            | Describes the three patches we applied (`upgrade_app` RSA bypass, `S90usb` always-on adbd, `S22override_mqtt_cert` bind-mount), the mksquashfs parameters, and the reproducible build recipe. Copy of `ankermake-m5/firmware/modified/README.md`. |
| `FLASH_v2_INSTRUCTIONS.md`      | Operator walkthrough for writing the v2 modified rootfs to eMMC via the SPL flasher. ~80 min flash time; BOOT 1+2 bridge; WDT-paced chunked writes. |
| `rootfs_patches/S22override_mqtt_cert` | New `/etc/init.d/` script added to the rootfs. Bind-mounts `/usr/data/override/make-us.crt` over `/usr/bin/make-us.crt` at boot — makes the Phase-3 MQTT broker redirect persistent. |
| `rootfs_patches/etc/init.d/S90usb` | Patched stock init script. Removes the gate that normally keeps adbd disabled unless `maker_app_sample` is running. Patched version starts USB-gadget + adbd at boot unconditionally. |
| `_gen_adb_keypair.py`           | Generator for the `adb_keys` / `m5_adbkey` / `m5_adbkey.pub` set the build injects. Writes an RSA-2048 keypair in ADB's expected format. **The key material itself is NOT included** — regenerate on your build host. |

## The three patches

### 1. `upgrade_app` RSA-verify bypass (binary patch)

Patches `/usr/bin/upgrade_app` in the rootfs to make the signature
check always succeed. 12 bytes at file offset `0xd794`:

```
0xd794:  3c1c0002  →  24020001   # li v0, 1
0xd798:  279cd9dc  →  03e00008   # jr ra
0xd79c:  0399e021  →  00000000   # nop (delay slot)
```

sha256:
- pristine `upgrade_app`: `<sha256-redacted>`
- patched   `upgrade_app`: `<sha256-redacted>`

Apply with:
```python
import struct
with open('upgrade_app', 'r+b') as f:
    f.seek(0xd794)
    f.write(struct.pack('<III', 0x24020001, 0x03e00008, 0x00000000))
```

Same length, same ELF structure, same dynamic deps. Drop-in
replacement. One patch neutralizes verification for every signed
component: `x2000`, `marlin`, `nozzle`, `mtbox`, `button`, `calibrate`,
`boost`, and the top-level `update` bundle.

### 2. `S90usb` — adbd always-on

Stock `/etc/init.d/S90usb` checks whether `maker_app_sample` or
`factory_test_5x` is running and exits early if neither is. Since
S90 runs before S99 (where those apps are launched), the gate always
trips on stock firmware — ADB is effectively disabled.

Patched version removes the gate. See `rootfs_patches/etc/init.d/S90usb`
(our version; mark 0755 when installed). adbd + USB-gadget come up
at boot, stay up even if `maker_app` crashes.

Companion file: a `/adb_keys` seed at the rootfs root. adbd auto-
authorizes any RSA pubkey listed there, so the first `adb connect`
succeeds without the Android "allow debugging?" dialog (which the
printer couldn't display anyway).

### 3. `S22override_mqtt_cert` — persistent MQTT cert override

New `/etc/init.d/S22override_mqtt_cert` (see `rootfs_patches/` for
the source). On every boot, if `/usr/data/override/make-us.crt` is
staged, bind-mounts it over `/usr/bin/make-us.crt`.

This is what makes the Phase-3 broker redirect survive reboots:
without this script, every power-cycle wipes the bind mount and
you'd need an admin host nearby to restore the override.

sha256 pristine `S90usb`: `<sha256-redacted>`
sha256 patched  `S90usb`: `<sha256-redacted>`

## Reproducible build recipe

From a fresh checkout of pristine rootfs:

```bash
# 0. Have the pristine rootfs2.img captured ($M5_RESEARCH/captures/rootfs2.img)
# 1. Extract
unsquashfs -d work/root ../../captures/rootfs2.img

# 2. Patch upgrade_app
python3 - <<'PY'
import struct, shutil
shutil.copy('work/root/usr/bin/upgrade_app', 'upgrade_app.pristine')
with open('work/root/usr/bin/upgrade_app', 'r+b') as f:
    f.seek(0xd794)
    f.write(struct.pack('<III', 0x24020001, 0x03e00008, 0x00000000))
PY

# 3. Replace S90usb with patched version
cp rootfs_patches/etc/init.d/S90usb work/root/etc/init.d/S90usb
chmod 755 work/root/etc/init.d/S90usb

# 4. Add new S22 script
cp rootfs_patches/S22override_mqtt_cert work/root/etc/init.d/S22override_mqtt_cert
chmod 755 work/root/etc/init.d/S22override_mqtt_cert

# 5. Generate + install ADB keypair
python3 _gen_adb_keypair.py       # writes m5_adbkey + m5_adbkey.pub + adb_keys
cp adb_keys work/root/adb_keys    # the pubkey-in-adbd-format file

# 6. Repack
mksquashfs work/root rootfs.img \
    -comp lzo -b 131072 -all-root -no-xattrs -noappend

# Target size: 62,533,632 bytes (matches pristine slot size with ~4.4 MiB slack)
# Expected sha256 depends on your own ADB pubkey; the structural bits match.
```

Build parameters that MUST match pristine:
- `mksquashfs` compressor: `lzo`
- Block size: `131072` (= 128 KiB)
- `-all-root -no-xattrs -noappend`
- Version 4.0, exportable, LZO compression

Install the ADB keypair on your workstation so adb trusts it:

```bash
mkdir -p ~/.android
cp m5_adbkey     ~/.android/adbkey
cp m5_adbkey.pub ~/.android/adbkey.pub
chmod 0600 ~/.android/adbkey
```

Flash with `../scripts/emmc-loader/pyflash.py` to LBA 18432
(inactive rootfs slot — slot 1). Then flip the OTA pointer to boot
it. See `FLASH_v2_INSTRUCTIONS.md`.

## Still-open design decisions documented in `modified-README.md`

- **Belt-and-suspenders:** also swap `/usr/bin/fw_pub_key.pem` with
  the public half of a key pair we control. Guards against any
  parallel verify path we might have missed.
- **Alternative entry:** could we land adbd via `factory_test_5x`'s
  startup path instead of a rootfs mod? Worth exploring if we ever
  need a less invasive foothold.

These aren't blockers for the current flow; noted for future work.

## Where the actual rebuilt binaries live

**Not here.** On the research machine at:

| File | Path | Size |
|---|---|---|
| Current rootfs | `$M5_RESEARCH/firmware/modified/rootfs.img` (symlink → v2) | 62,533,632 B |
| v1 backup       | `$M5_RESEARCH/firmware/modified/rootfs.v1.img` | 62,533,632 B |
| v2 explicit     | `$M5_RESEARCH/firmware/modified/rootfs.v2.img` | 62,533,632 B |
| ota pointer     | `$M5_RESEARCH/firmware/modified/ota.img` | 1 MiB |
| patched upgrade_app (standalone) | `$M5_RESEARCH/firmware/modified/upgrade_app` | 83,488 B |

sha256:
- v1 `rootfs.img`: `<sha256-redacted>`
- v2 `rootfs.img`: `<sha256-redacted>`

**If you need those exact bytes** for the test printer (same ADB
key identity), reference them in place. If you're building for a
different printer, regenerate from this directory's recipe — you
want a different ADB keypair anyway.

## Privacy

- Never copy `$M5_RESEARCH/firmware/modified/adb_keys/m5_adbkey`
  (the private half) anywhere.
- The ADB pub key is less sensitive but is tied to the private key —
  if someone has your pub key and knows what device trusts it, they
  know exactly which private key gets ADB on your printer. Keep both
  private by default.
- Regenerating with `_gen_adb_keypair.py` for each printer is cheap
  and gives you a clean per-device identity.
