# Anker binary inventory — what we're replacing

What runs on the stock M5 that we have to replace (or explicitly
decide to keep). Inventoried from a live printer.

## Userspace binaries (/usr/bin, selected)

| Binary                | Size    | What it does                                      | Our plan   |
|-----------------------|---------|---------------------------------------------------|------------|
| `maker_app_sample`    | 7.2 MiB | Main app: Marlin driver + UI + MQTT + camera     | **delete** |
| `maker_app_daemon.sh` | 5.7 KiB | Respawn watchdog                                  | **delete** (`m5-sv`) |
| `upgrade_app`         | 83 KiB  | OTA installer (we patched RSA-verify bypass)      | delete (new OTA)   |
| `upgrade_cmd`         | 7.6 KiB | OTA worker                                        | delete (new OTA)   |
| `ak_wifi`             | ?       | Wi-Fi manager                                     | delete (wpa_supplicant)|
| `factory_test_5x`     | ?       | Factory QA                                        | delete |
| `cs2p2p_*` (lib)      | varies  | ThroughTek/Kalay P2P SDK for Anker remote view   | delete |
| `openssl`             | stock   | from Buildroot                                    | **keep** |
| `curl`                | stock   | from Buildroot                                    | keep |
| `adb`/`adbd`          | stock   | debug                                             | keep (dev only) |
| `dropbear`/`ssh`      | ?       | not present by default                            | **ADD** (admin) |
| `wpa_supplicant`      | stock   | Wi-Fi                                             | keep |
| `tailscaled` + `tailscale` | n/a | not present (ADD, optional)                       | **ADD** (optional, for VPN self-register hook) |

## Shared libraries (/usr/lib, selected)

| Library                     | What                                      | Plan |
|-----------------------------|-------------------------------------------|------|
| `libzzlog.so`               | Elog-based encrypted logging              | **delete** |
| `libsecurity.so`            | OpenSSL wrappers + AES/RSA                | delete |
| `libjzdl.m.so`              | Ingenic deep-learning runtime             | keep (future AI) |
| `libturbojpeg.so.0`         | fast JPEG encode                          | keep (camera) |
| `libyuv.so`                 | YUV→RGB                                   | keep (camera) |
| `libjpeg.so.8`              | JPEG baseline                             | keep |
| `libpng16.so.16`            | PNG                                       | keep |
| `lib3Dprint.so`             | Anker proprietary?                        | audit → likely delete |
| `libhardware2.so`           | Anker                                     | audit |
| `libasound.so.2`            | ALSA                                      | keep (buzzer) |

## Init scripts (/etc/init.d)

Ordered as they run:

| Script                      | Role                                   | Plan |
|-----------------------------|----------------------------------------|------|
| `S10mdev`                   | mdev (udev-lite)                       | keep |
| `S11module_driver_default`  | load kernel modules                    | keep |
| `S12animation_display_shell`| splash frames                          | **replace** with our splash |
| `S16h264_server`            | h264 video server                      | **delete** |
| `S20urandom`                | urandom init                           | keep |
| `S21mount_mmc_ext4`         | mount /usr/config + /usr/data          | keep |
| `S22override_mqtt_cert`     | (OURS, v2) bind-mount cert             | **delete** (not needed when we own the stack) |
| `S30dbus`                   | dbus                                   | drop unless touch input or Wi-Fi turns out to need it |
| `S40network`                | ifconfig                               | keep |
| `S43/S44/S83/S84 wifi_bcm*` | Broadcom Wi-Fi bringup                 | keep (needs their proprietary blobs) |
| `S90usb`                    | USB gadget (adbd)                      | keep (dev); maybe guard behind dev-mode flag |
| `S99maker_app_shell`        | starts maker_app_sample                | **replace** with `S60m5-bootwatchdog` + `S65m5-sv` |

## Kernel modules (/root/module_driver)

Keep all. These are the kernel's device drivers (LCD, camera, Wi-Fi,
buzzer, filament sense, etc.) — not worth replacing:

- `camera_light.ko`, `pwm_backlight.ko`, `pwm_buzzer.ko`
- `lcd_ili6485.ko`, `soc_fb.ko`, `soc_fb_layer_mixer.ko`
- `material_detect.ko`, `poweroff_detect.ko`
- `sensor_sc301_mipi.ko`, `soc_camera.ko`
- `cywdhd.ko` (Broadcom Wi-Fi), `keyboard_gpio_add.ko`
- `soc_adc.ko`, `soc_dtrng.ko`, `soc_efuse.ko`, `soc_gpio.ko`, etc.
- `rmem_manager.ko` (reserved memory for camera buffers)

## Config files we need to grok

| Path                                    | Contents                       |
|-----------------------------------------|--------------------------------|
| `/usr/config/param_dir/nvs_app`         | flat KV printer config         |
| `/usr/config/upgrade/*.key`             | Anker's upgrade RSA keypair    |
| `/usr/bin/make-us.crt`, `cert_ca.crt`   | TLS cert pinning               |
| `/usr/bin/log_pub_key.pem`              | log encryption public key      |
| `/usr/bin/fw_pub_key.pem`               | firmware signing public key    |
| `/usr/bin/model_pub_key.pem`            | ???                            |

Our replacement stack **does not use any of these**. We ship:

| Path                           | Contents                                    |
|--------------------------------|---------------------------------------------|
| `/etc/m5-agent/printer.json`   | SN, name, model, prefs                      |
| `/etc/m5-agent/wifi.json`      | Wi-Fi config (password in vault)            |
| `/etc/m5-agent/vault.sealed`   | sealed secrets, incl. backend bearer token  |
| `/etc/m5-agent/trust.pem`      | backend CA cert                             |
| `/etc/m5-agent/tailscale.json` | optional; Headscale URL (key in vault)      |

## What we have to NOT break

- Anker's Marlin firmware OTA path (we might ship Marlin updates
  through it eventually).
- The kernel's ability to drive the LCD, camera, wifi, buzzer. If our
  agent can't read `/dev/video0`, `/dev/fb0`, `/sys/class/leds/*`,
  `/dev/input/event*`, we lose the printer.
- The dual-slot kernel+rootfs scheme (we keep it for recovery).
