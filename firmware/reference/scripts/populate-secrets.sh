#!/bin/bash
# populate-secrets.sh
#
# After you've captured your printer's config.img + pristine partition
# snapshots (per scripts/recovery/building-your-own-backup.md), this
# script extracts device-specific values into an env file that every
# restore / flash / decrypt script can source.
#
# Nothing in THIS repository ever contains your key bytes or SHAs.
# The env file lives OUTSIDE the repo (default ~/.m5-env), and the
# extracted key material lives OUTSIDE the repo too (default
# ~/.m5-secrets/).
#
# Usage:
#   ./populate-secrets.sh \
#       --config-img   /path/to/your/config.img \
#       --backup-dir   /path/to/your/m5-backup \
#       [--out-env     ~/.m5-env] \
#       [--secrets-dir ~/.m5-secrets] \
#       [--nvs-app     /path/to/pulled/nvs_app]   # adds the DUID
#
# After running, source the env file in whatever shell you'll use for
# recovery / flashing work:
#
#   source ~/.m5-env
#
# All other scripts in this directory tree reference these variables
# rather than hardcoded paths or values.

set -euo pipefail

# ---- defaults -------------------------------------------------------

CONFIG_IMG=""
NVS_APP=""
BACKUP_DIR=""
OUT_ENV="$HOME/.m5-env"
SECRETS_DIR="$HOME/.m5-secrets"

# ---- parse args -----------------------------------------------------

usage() {
    sed -n '2,/^set -euo/p' "$0" | head -30
    exit 1
}

while [ $# -gt 0 ]; do
    case "$1" in
        --config-img)    CONFIG_IMG="$2";   shift 2 ;;
        --backup-dir)    BACKUP_DIR="$2";   shift 2 ;;
        --out-env)       OUT_ENV="$2";      shift 2 ;;
        --secrets-dir)   SECRETS_DIR="$2";  shift 2 ;;
        --nvs-app)       NVS_APP="$2";      shift 2 ;;
        -h|--help)       usage ;;
        *) echo "unknown option: $1" >&2; usage ;;
    esac
done

[ -n "$CONFIG_IMG"  ] && [ -f "$CONFIG_IMG" ]  || { echo "err: --config-img missing or not a file"  >&2; exit 2; }
[ -n "$BACKUP_DIR"  ] && [ -d "$BACKUP_DIR" ]  || { echo "err: --backup-dir missing or not a dir"  >&2; exit 2; }

for cmd in python3 openssl sha256sum strings; do
    command -v "$cmd" >/dev/null || { echo "err: $cmd not installed" >&2; exit 3; }
done

# ---- prepare output locations --------------------------------------

mkdir -p "$SECRETS_DIR"
chmod 0700 "$SECRETS_DIR"

echo "[1/5] extracting RSA PEMs from $CONFIG_IMG ..."

python3 -I <<PYEOF
import os, re, sys
cfg = open("$CONFIG_IMG", "rb").read()
secrets_dir = os.path.expanduser("$SECRETS_DIR")
pattern = re.compile(
    rb'-----BEGIN RSA (PRIVATE|PUBLIC) KEY-----'
    rb'.+?'
    rb'-----END RSA (PRIVATE|PUBLIC) KEY-----',
    re.DOTALL,
)
found = []
for m in pattern.finditer(cfg):
    kind    = m.group(1).decode().lower()
    offset  = m.start()
    pem     = m.group(0)
    name    = f'rsa_{kind}_at_0x{offset:06x}.pem'
    path    = os.path.join(secrets_dir, name)
    # Append a trailing newline — PEM convention; openssl accepts both
    # forms but tooling that counts lines or diffs against upstream
    # PEMs prefers the trailing \n.
    with open(path, 'wb') as fp:
        fp.write(pem)
        if not pem.endswith(b'\n'):
            fp.write(b'\n')
    os.chmod(path, 0o600)
    found.append((offset, kind, path))
    print(f'    found {kind:7s} at offset 0x{offset:06x} -> {path}')
if not found:
    print('err: no RSA PEMs found in config.img', file=sys.stderr)
    sys.exit(4)

# Identify which PEM is upgrade.key by matching its public-half modulus
# to a nearby public-key entry. Fallback: label by offset for manual review.
by_kind = {'private': [], 'public': []}
for off, kind, path in found:
    by_kind[kind].append((off, path))

# Heuristic: upgrade.pub + upgrade.key live NEAR each other in a known
# high-offset range (observed on this hardware). The lowest-offset
# public key is usually upgrade.pub; the matching private key sits at
# approximately the same offset range.
upgrade_pub = None
upgrade_key = None
if by_kind['public']:
    upgrade_pub = by_kind['public'][0][1]  # first public = typically upgrade.pub
    # Find the private key whose modulus matches (same n = same keypair)
    from subprocess import check_output
    pub_modulus = check_output(['openssl', 'rsa', '-pubin', '-modulus',
                                '-noout', '-in', upgrade_pub]).decode().strip()
    for off, priv in by_kind['private']:
        try:
            priv_modulus = check_output(['openssl', 'rsa', '-modulus',
                                         '-noout', '-in', priv],
                                        stderr=open(os.devnull, 'w')).decode().strip()
            if priv_modulus == pub_modulus:
                upgrade_key = priv
                break
        except Exception:
            pass

with open(os.path.join(secrets_dir, '.pem_inventory'), 'w') as f:
    for off, kind, path in found:
        f.write(f'{off:08x}\t{kind}\t{path}\n')

# Emit stable "role" symlinks so downstream scripts can reference a
# consistent name regardless of offset.
for role, target in (('upgrade.pub', upgrade_pub), ('upgrade.key', upgrade_key)):
    if target:
        link = os.path.join(secrets_dir, role)
        if os.path.islink(link) or os.path.exists(link):
            os.unlink(link)
        os.symlink(os.path.basename(target), link)
        print(f'    role {role:12s} -> {os.path.basename(target)}')
    else:
        print(f'    WARN: could not identify {role} automatically; see .pem_inventory')
PYEOF

echo "[2/5] extracting plaintext identifiers from config.img ..."

# Everything here is device-identity material; mask when echoing to terminal.
mask() { local s="$1"; local n=${#s}; printf '%s%s\n' "${s:0:4}" "$(printf '%*s' $((n>4?n-4:0)) '' | tr ' ' 'x')"; }

# Field names in config.img (observed layout): AesKey, MqttPwd (= MAC
# without colons), MqttClientId (contains SN as the suffix after the
# last underscore), Domain, MqttBroker. There is NO standalone `Sn=`
# or `DUID=` field in config.img itself — DUID lives in nvs_app on
# the live printer (/usr/config/param_dir/nvs_app via adb), not here.
CLIENT_ID=$(strings -n 6 "$CONFIG_IMG"   | grep -m1 '^MqttClientId='  | cut -d= -f2- || true)
AES_KEY_HEX=$(strings -n 6 "$CONFIG_IMG" | grep -m1 '^AesKey='        | cut -d= -f2- || true)
PRINTER_MAC=$(strings -n 6 "$CONFIG_IMG" | grep -m1 '^MqttPwd='       | cut -d= -f2- || true)
DOMAIN=$(strings -n 6 "$CONFIG_IMG"      | grep -m1 '^Domain='        | cut -d= -f2- || true)
BROKER=$(strings -n 6 "$CONFIG_IMG"      | grep -m1 '^MqttBroker='    | cut -d= -f2- || true)

# Derive SN from MqttClientId ("dev_fdm_<check-code>_<SN>" shape)
PRINTER_SN=$(echo "$CLIENT_ID" | awk -F_ '{print $NF}' || true)

# DUID requires live-printer access; populate-secrets.sh can't extract
# it from config.img alone. Document this for the operator.
PRINTER_DUID=""
[ -z "$NVS_APP" ] || PRINTER_DUID=$(grep -aoE '[A-Z]{5,8}-[0-9]{6}-[A-Z]{5}' "$NVS_APP" | head -1 || true)
DUID_NOTE="DUID is not in config.img. adb pull /usr/config/param_dir/nvs_app, then pass --nvs-app"

echo "    SN (from MqttClientId):  $(mask "$PRINTER_SN")"
echo "    DUID:                    $([ -n "$PRINTER_DUID" ] && mask "$PRINTER_DUID" || echo "<unset, see note below>")"
echo "    MAC (from MqttPwd):      $(mask "$PRINTER_MAC")"
echo "    AES key:                 $(mask "${AES_KEY_HEX}")  (${#AES_KEY_HEX} hex chars; expect 64)"
echo "    Domain:                  ${DOMAIN:-<not set>}"
echo "    Broker:                  ${BROKER:-<not set>}"
echo "    note: $DUID_NOTE"

[ "${#AES_KEY_HEX}" -eq 64 ] || echo "    WARN: AES key wasn't 64 hex chars; config.img may be a different firmware revision"

echo "[3/5] computing sha256 of pristine captures in $BACKUP_DIR ..."

compute_sha() {
    local name="$1"
    local path="$BACKUP_DIR/$name"
    if [ -f "$path" ]; then
        sha256sum "$path" | cut -d' ' -f1
    else
        echo ""
    fi
}

OTA_PTR_SHA=$(compute_sha pristine_ota_pointer.bin)
KERNEL_SHA=$(compute_sha pristine_kernel.img)
ROOTFS_SHA=$(compute_sha pristine_rootfs.img)
PRE_GPT_SHA=$(compute_sha pre_gpt.bin)
CONFIG_SHA=$(sha256sum "$CONFIG_IMG" | cut -d' ' -f1)

for v in OTA_PTR_SHA KERNEL_SHA ROOTFS_SHA PRE_GPT_SHA; do
    val="${!v}"
    if [ -n "$val" ]; then
        echo "    $v: ${val:0:16}..."
    else
        echo "    $v: <$(echo "$v" | tr '_' ' ' | tr '[:upper:]' '[:lower:]') not found in $BACKUP_DIR>"
    fi
done

echo "[4/5] copying config.img into $SECRETS_DIR ..."
cp "$CONFIG_IMG" "$SECRETS_DIR/config.img"
chmod 0600 "$SECRETS_DIR/config.img"

echo "[5/5] writing env file to $OUT_ENV ..."

cat > "$OUT_ENV" <<ENVEOF
# m5 recovery / rebuild env — generated $(date -u +%Y-%m-%dT%H:%M:%SZ)
# by populate-secrets.sh. Device-specific; keep private.
#
# Source this file before running any restore / flash / decrypt script:
#     source $OUT_ENV
#
# Permissions on this file must be 0600 or stricter.

# ---- printer identity (plaintext from config.img) ----
export M5_PRINTER_SN="$PRINTER_SN"
export M5_PRINTER_DUID="$PRINTER_DUID"
export M5_PRINTER_MAC="$PRINTER_MAC"
export M5_AES_KEY_HEX="$AES_KEY_HEX"
export M5_DOMAIN="$DOMAIN"
export M5_MQTT_BROKER="$BROKER"
export M5_MQTT_CLIENT_ID="$CLIENT_ID"

# ---- extracted key material (file paths; not values) ----
export M5_SECRETS_DIR="$SECRETS_DIR"
export M5_CONFIG_IMG="$SECRETS_DIR/config.img"
export M5_UPGRADE_KEY="$SECRETS_DIR/upgrade.key"
export M5_UPGRADE_PUB="$SECRETS_DIR/upgrade.pub"

# ---- pristine capture paths ----
export M5_BACKUP_DIR="$BACKUP_DIR"
export M5_PRISTINE_OTA_PTR="$BACKUP_DIR/pristine_ota_pointer.bin"
export M5_PRISTINE_KERNEL="$BACKUP_DIR/pristine_kernel.img"
export M5_PRISTINE_ROOTFS="$BACKUP_DIR/pristine_rootfs.img"
export M5_PRE_GPT="$BACKUP_DIR/pre_gpt.bin"

# ---- integrity: expected sha256 of each pristine blob ----
export M5_PRISTINE_OTA_PTR_SHA="$OTA_PTR_SHA"
export M5_PRISTINE_KERNEL_SHA="$KERNEL_SHA"
export M5_PRISTINE_ROOTFS_SHA="$ROOTFS_SHA"
export M5_PRE_GPT_SHA="$PRE_GPT_SHA"
export M5_CONFIG_IMG_SHA="$CONFIG_SHA"

# ---- optional: your ADB keypair (set by hand after generating) ----
# export M5_ADBKEY="\$HOME/.android/adbkey"
# export M5_ADBKEY_PUB="\$HOME/.android/adbkey.pub"

# ---- optional: your deployment endpoints ----
# export M5_BACKEND_HOST="my-backend.local:8443"
# export M5_BROKER_HOST="my-broker.local"
# export M5_FIRMWARE_DIR="\$HOME/m5-firmware"   # OTA downloads + decrypted output
# export M5_SPL_BIN="\$HOME/tools/ingenic-usbboot/spl.bin"
ENVEOF

chmod 0600 "$OUT_ENV"

echo
echo "DONE."
echo
echo "To use these values:"
echo "    source $OUT_ENV"
echo
echo "Everything that follows runs from env vars; no editing of"
echo "restore / flash / decrypt scripts needed."
echo
echo "If you intend to use adb for recovery, generate an ADB keypair:"
echo "    python3 ../firmware-images/_gen_adb_keypair.py"
echo "then edit $OUT_ENV to point M5_ADBKEY / M5_ADBKEY_PUB at it."
