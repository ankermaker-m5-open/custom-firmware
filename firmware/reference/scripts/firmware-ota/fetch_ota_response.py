#!/usr/bin/env python3
"""Call Anker's OTA API and save the full JSON response to disk — WITHOUT
downloading the firmware (which we already have).

Lets us re-read every field (sign, md5, size, ciphertext layout hints, etc.)
that fetch_firmware.py truncated at 4000 chars.
"""
import os, sys, json, pathlib
# Override with M5_PROTOCOL_DIR if libflagship lives elsewhere.
REPO = pathlib.Path(os.environ.get("M5_PROTOCOL_DIR", pathlib.Path(__file__).resolve().parents[5]))
sys.path.insert(0, str(REPO))

from libflagship.httpapi import AnkerHTTPHubApiV2
from libflagship.seccode import create_check_code_v1

OUT = pathlib.Path(os.environ.get("M5_FIRMWARE_DIR", pathlib.Path.home() / "m5-firmware")) / "encrypted"
OUT.mkdir(parents=True, exist_ok=True)

def printer_identity():
    """SN, MAC (no colons), model and region: M5_* env first, then ankerctl's config."""
    path = pathlib.Path.home() / ".config/ankerctl/default.json"
    cfg = json.loads(path.read_text()) if path.exists() else {}
    printer = next((p for p in cfg.get("printers", [])
                    if p.get("sn") == os.environ.get("M5_PRINTER_SN", p.get("sn"))), {})
    sn  = os.environ.get("M5_PRINTER_SN") or printer.get("sn")
    mac = (os.environ.get("M5_PRINTER_MAC") or printer.get("wifi_mac") or "").replace(":", "")
    region = os.environ.get("M5_REGION") or cfg.get("account", {}).get("region") or "us"
    if not sn or not mac:
        sys.exit("M5_PRINTER_SN and M5_PRINTER_MAC are not set; run: source ~/.m5-env")
    return sn, mac.encode(), printer.get("model") or "V8111", region.lower()


sn, mac, model, region = printer_identity()

sec_ts, sec_code = create_check_code_v1(sn.encode(), mac)
sec_code = sec_code.decode() if isinstance(sec_code, bytes) else sec_code
sec_ts   = sec_ts.decode()   if isinstance(sec_ts, bytes)   else sec_ts

api = AnkerHTTPHubApiV2(region=region)
versions_to_try = ["V1", "V3.0.60", "V3.0.70", "V3.0.75", "V3.1.0", "V3.3.19"]
resp = None
for cv in versions_to_try:
    try:
        resp = api.ota_get_rom_version(
            printer_sn=sn, sec_code=sec_code, sec_ts=sec_ts,
            device_type=model, current_version_name=cv,
        )
        dst = OUT / f"ota_response_{cv}.json"
        dst.write_text(json.dumps(resp, indent=2))
        print(f"[ok]  cv={cv!r} -> {dst}")
        # Print the full response so we can see every field
        print(json.dumps(resp, indent=2))
        break
    except Exception as e:
        print(f"[warn] cv={cv!r} -> {e}")

if resp is None:
    sys.exit("No firmware info returned by server.")
