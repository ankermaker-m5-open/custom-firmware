# Local MQTT broker setup (stock-userspace printers)

Files: `scripts/mqtt-setup/`. Needed only while the printer still runs Anker's
app; the custom agent does not use MQTT.

```bash
source ~/.m5-env                      # M5_BROKER_HOST, M5_PRINTER_SN
cd scripts/mqtt-setup
./gen-self-signed.sh                  # CA + server cert for M5_BROKER_HOST
docker compose up -d                  # TLS on 8789, plaintext on 1883
./push-cert-to-printer.sh mosquitto/certs/ca.crt
```

The printer should connect within about 5 seconds.

**Using your own certificate:** put the **root CA** in `mosquitto/certs/ca.crt`,
leaf plus intermediates in `server.crt`, and the key (0600) in `server.key`. For
Let's Encrypt the root is ISRG Root X1
(<https://letsencrypt.org/certs/isrgrootx1.pem>). The certificate must cover the
exact name or IP the printer dials.

## Topics

| Printer | Topic | Purpose |
|---|---|---|
| subscribes | `/device/maker/$M5_PRINTER_SN/command` | app commands |
| subscribes | `/device/maker/$M5_PRINTER_SN/query` | app queries |
| subscribes | `/smart/maker/$M5_PRINTER_SN/command` | smart-assistant commands |
| subscribes | `/server/maker/$M5_PRINTER_SN/command` | server commands |
| publishes | `/phone/maker/$M5_PRINTER_SN/notice` | telemetry, about every 3 s |

Payload encryption: `mqtt-payload-format.md`. Surviving reboots:
`mqtt-persistence-reflash.md`. The broker accepts any client, so keep it on the
LAN. `$SYS/broker/#` has broker health metrics.
