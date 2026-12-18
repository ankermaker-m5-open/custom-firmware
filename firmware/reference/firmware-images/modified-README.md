# Modified firmware binaries

Patches we've built on top of the pristine capture in `../pristine/`. Each
patch is a minimal, reversible change to one file. The pristine source and
a sha256 of both halves are noted so the patch is trivially re-applicable
to any future firmware pull.

## upgrade_app (RSA-verify bypass)

Target: `pristine/rootfs2/usr/bin/upgrade_app` (83 488 B stripped MIPS ELF).
Patches the wrapper `update_cfg_file_verify` at VMA `0x0040d794` (file offset
`0xd794`) to return 1 unconditionally. All 9 call sites compare the return
to 1 (directly or via the first call's value saved at `1400(sp)`), so this
one patch neutralizes the signature check on every signed component:
`x2000`, `marlin`, `nozzle`, `mtbox`, `button`, `calibrate`, `boost`, and
the top-level `update` bundle.

Patch (12 bytes replaced):

| Offset    | Original | Patched | Mnemonic |
|-----------|----------|---------|----------|
| `0xd794`  | `3c1c0002` | `24020001` | `li v0, 1` |
| `0xd798`  | `279cd9dc` | `03e00008` | `jr ra` |
| `0xd79c`  | `0399e021` | `00000000` | `nop` (delay slot) |

sha256:
- pristine: `<sha256-redacted>`
- patched : `<sha256-redacted>`

Reversible by writing the three pristine words back.

To apply from scratch:
```python
import struct
with open('upgrade_app', 'r+b') as f:
    f.seek(0xd794)
    f.write(struct.pack('<III', 0x24020001, 0x03e00008, 0x00000000))
```

This file is a drop-in replacement; same length, same ELF structure, same
dynamic deps. Put it at `/usr/bin/upgrade_app` in a modified rootfs and the
device accepts any firmware component we hand it, signed or not.

## adbd always-on (rootfs patches)

Target: `pristine/rootfs2/etc/init.d/S90usb`. Patches the pre-check that
exits when neither `maker_app_sample` nor `factory_test_5x` is running.
Since S90 runs before S99 (where the apps are launched), the gate always
trips on stock firmware — ADB is effectively disabled. Removing the gate
starts USB-gadget + adbd at boot and keeps them up even if `maker_app`
crashes.

Diff: 10 lines of `ps -ef | grep` gate → 6 lines of comment + one echo.
`bash -n` syntax-clean. Same executable bit as pristine.

Companion file: `rootfs_patches/adb_keys` (goes to `/adb_keys` at the
rootfs root). adbd checks `/adb_keys` and `/data/misc/adb/adb_keys`; any
RSA pub key listed there is auto-authorized, so first connect succeeds
without the Android "allow debugging?" dialog the printer couldn't show
anyway.

The matching private key is in `adb_keys/m5_adbkey` (PKCS#1 PEM, mode
0600). Installing it on the host:
```
mkdir -p ~/.android
cp firmware/modified/adb_keys/m5_adbkey ~/.android/adbkey
cp firmware/modified/adb_keys/m5_adbkey.pub ~/.android/adbkey.pub
chmod 0600 ~/.android/adbkey
```
Then `adb devices` will see the printer as authorized.

sha256:
- pristine S90usb : `<sha256-redacted>`
- patched S90usb  : `<sha256-redacted>`

## S22override_mqtt_cert (bind-mount our CA at boot)

Target: new file `/etc/init.d/S22override_mqtt_cert` in the rootfs.
Runs after `S21mount_mmc_ext4` (mounts `/usr/data`) and well before
`S99maker_app_shell` (starts `maker_app`).

Behavior: if `/usr/data/override/make-us.crt` is staged, bind-mount it
over `/usr/bin/make-us.crt`. Idempotent; no-op if not staged.

This is what makes the Phase-3 broker redirect (see
`ankermake-m5-mqtt`) survive a printer reboot without any admin host
being nearby.

Source: `rootfs_patches/S22override_mqtt_cert` (bash-clean, 755).

## Built squashfs: `rootfs.img` (v2, mqtt-cert-persistent)

Second build adds the init-script above on top of v1 (upgrade_app
RSA bypass + S90usb unlocked + `/adb_keys`).

`rootfs.img` always points at the current build; prior builds are
kept as `rootfs.vN.img` for rollback.

| Version | Mods | sha256 | size |
|---|---|---|---|
| v1 | upgrade_app patch, S90usb unlocked, `/adb_keys` | `<sha256-redacted>` | 62,533,632 B |
| v2 | v1 + `S22override_mqtt_cert` | `<sha256-redacted>` | 62,533,632 B |

Build parameters (matched to pristine where it matters):
- `mksquashfs -comp lzo -b 131072 -all-root -no-xattrs -noappend`
- Version 4.0, exportable, LZO, 131072 blocksize.
- v2 has 1391 inodes (pristine 1389; +1 `/adb_keys`, +1 `S22`).
- Padded to 62,533,632 B — fits in the 64 MiB partition with 4.36 MiB slack.

Round-trip verified: unsquashfs of each built image produces files
whose sha256 matches our patched sources.

sha256:
- pristine `rootfs2.img`: `<sha256-redacted>`

Reproducible build (from v1 or pristine):
```
unsquashfs -d work/root rootfs.img            # or pristine_rootfs2.img
cp rootfs_patches/S22override_mqtt_cert       work/root/etc/init.d/
cp rootfs_patches/S90usb                      work/root/etc/init.d/
cp rootfs_patches/adb_keys                    work/root/
cp upgrade_app                                work/root/usr/bin/
mksquashfs work/root rootfs.img \
    -comp lzo -b 131072 -all-root -no-xattrs -noappend
```

## Still to decide

- **Belt-and-suspenders:** also swap `/usr/bin/fw_pub_key.pem` with the
  public half of a key pair we control. Even if there's a parallel verify
  path we missed, properly-signed components would pass.
- **Entry point:** modify the rootfs squashfs, write it to the inactive
  slot (LBA 18432) via the SPL write path, flip `/ota` pointer, boot.
- Alternative entry via `factory_test_5x`, which starts `adbd` per
  `etc/init.d/S90usb` — may give a userspace route without SPL writes.
