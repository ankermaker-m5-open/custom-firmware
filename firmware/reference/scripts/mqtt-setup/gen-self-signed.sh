#!/bin/bash
# Generate a self-signed CA + server cert for DEV/TEST use.
#
# For production, replace ca.crt/server.crt/server.key with your real
# cert and matching private key, then just push ca.crt to the printer.
#
# Usage:
#   ./gen-self-signed.sh <broker-ip-or-hostname> [extra-san ...]
# Example:
#   ./gen-self-signed.sh <BACKEND_HOST_IP> m5-broker.local

set -euo pipefail

[ $# -ge 1 ] || set -- ${M5_BROKER_HOST:-}
if [ $# -lt 1 ]; then
    echo "usage: $0 <broker-ip-or-hostname> [additional-SAN ...]   (or set M5_BROKER_HOST)" >&2
    exit 1
fi

CN=$1
shift
EXTRA_SAN=("$@")

CERTS=$(cd "$(dirname "$0")" && pwd)/mosquitto/certs
mkdir -p "$CERTS"
cd "$CERTS"

# Build SAN line: IP:... for anything that parses as IPv4, DNS:... otherwise.
san_line="subjectAltName = "
sep=""
add_san() {
    local v="$1"
    local prefix
    if [[ "$v" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]]; then prefix="IP:$v"
    else                                                prefix="DNS:$v"; fi
    san_line+="${sep}${prefix}"; sep=","
}
add_san "$CN"
for s in "${EXTRA_SAN[@]}"; do add_san "$s"; done

echo "[+] generating CA"
openssl genrsa -out ca.key 2048 2>/dev/null
openssl req -new -x509 -days 3650 -key ca.key -out ca.crt \
  -subj "/C=US/ST=Local/O=M5-mqtt/CN=m5-mqtt-ca" 2>/dev/null

echo "[+] generating server key + CSR + cert (CN=$CN)"
openssl genrsa -out server.key 2048 2>/dev/null
cat > server.ext <<EOF
$san_line
basicConstraints  = CA:FALSE
keyUsage          = digitalSignature,keyEncipherment
extendedKeyUsage  = serverAuth
EOF
openssl req -new -key server.key -out server.csr \
  -subj "/C=US/ST=Local/O=M5-mqtt/CN=$CN" 2>/dev/null
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -days 3650 -out server.crt -extfile server.ext 2>/dev/null

chmod 600 server.key ca.key
chmod 644 server.crt ca.crt

echo "[+] done. files in $CERTS"
ls -la "$CERTS"
echo
echo "Next:"
echo "  1. docker compose up -d"
echo "  2. ./push-cert-to-printer.sh <broker-host-or-ip>"
