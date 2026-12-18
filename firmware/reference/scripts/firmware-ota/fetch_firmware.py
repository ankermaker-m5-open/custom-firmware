#!/usr/bin/env python3
"""Call Anker's OTA API to get the current rom-version info for the bound M5
printer, then download the referenced firmware blob (encrypted) into
$M5_FIRMWARE_DIR/encrypted (default ~/m5-firmware/encrypted).

Reads M5_PRINTER_SN / M5_PRINTER_MAC / M5_REGION from the environment
(source ~/.m5-env), falling back to ~/.config/ankerctl/default.json. The call is authorized by the user who ran this.
"""
import os, sys, json, pathlib, hashlib, time
# Override with M5_PROTOCOL_DIR if libflagship lives elsewhere.
REPO = pathlib.Path(os.environ.get("M5_PROTOCOL_DIR", pathlib.Path(__file__).resolve().parents[5]))
sys.path.insert(0, str(REPO))

from libflagship.httpapi import AnkerHTTPHubApiV1, AnkerHTTPHubApiV2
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

print(f"[info] model={model}  region={region}")

# V2 "sec code" path — the current Anker firmware uses /v2/hub/ota/get_rom_version
sec_ts, sec_code = create_check_code_v1(sn.encode(), mac)
sec_code = sec_code.decode() if isinstance(sec_code, bytes) else sec_code
sec_ts   = sec_ts.decode()   if isinstance(sec_ts, bytes)   else sec_ts
print(f"[info] sec_ts={sec_ts}")

api = AnkerHTTPHubApiV2(region=region)
# Try with a very low current_version_name so the server returns the latest
versions_to_try = ["V1", "V3.0.60", "V3.0.70", "V3.0.75", "V3.1.0"]
resp = None
for cv in versions_to_try:
    try:
        resp = api.ota_get_rom_version(
            printer_sn=sn, sec_code=sec_code, sec_ts=sec_ts,
            device_type=model, current_version_name=cv,
        )
        print(f"[ok ] API returned data with current_version_name={cv!r}:")
        print(json.dumps(resp, indent=2)[:4000])
        break
    except Exception as e:
        print(f"[warn] current_version_name={cv!r} -> {e}")

if resp is None:
    sys.exit("No firmware info returned by server.")

# Walk the response for any download url — common fields: rom_url, url, download_url, download
def _urls(o, out):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, str) and v.startswith(("http://", "https://")) and \
               any(e in v.lower() for e in (".bin", ".aki", ".tar", ".gz", ".zip", ".fw", "/ota/", "/upgrade/")):
                out.append((k, v))
            _urls(v, out)
    elif isinstance(o, list):
        for x in o: _urls(x, out)
urls = []
_urls(resp, urls)
print("\n[info] downloadable URLs found:")
for k, u in urls:
    print(f"  {k}: {u}")

for i, (k, u) in enumerate(urls):
    fname = u.rsplit("/", 1)[-1].split("?", 1)[0] or f"firmware_{i}.bin"
    dst = OUT / fname
    print(f"\n[dl ] {u}\n  -> {dst}")
    import requests
    r = requests.get(u, stream=True, timeout=60)
    r.raise_for_status()
    size = 0
    with open(dst, "wb") as fh:
        for chunk in r.iter_content(65536):
            fh.write(chunk); size += len(chunk)
    sha = hashlib.sha256(dst.read_bytes()).hexdigest()
    print(f"  wrote {size} bytes, sha256={sha}")

print(f"\n[done] files in {OUT}:")
for p in sorted(OUT.iterdir()):
    print(f"  {p.name}  {p.stat().st_size} bytes")
