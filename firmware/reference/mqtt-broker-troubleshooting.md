# Troubleshooting

## Printer never connects, broker sees nothing

- Confirm the printer resolves the broker hostname / can reach the IP.
  From the printer's shell:
  ```
  adb shell 'ping -c 3 <broker-ip>'
  ```
- Confirm port 8789 is open on the broker host (firewall, container
  publish). From the broker host:
  ```
  ss -tlnp | grep 8789
  ```
- Decrypt the printer's `maker_app.log` and look for
  `zz_mqtt_connect: mqtt url:…` — confirms what URL the printer is
  actually dialing after your edit.

## Broker logs: "SSL handshake failed"

- The CA cert you pushed does NOT match the CA that signed
  `server.crt`. The printer's pin is file-based — whatever is at
  `/usr/bin/make-us.crt` *is* the trusted leaf/CA. If your server
  cert is signed by an intermediate, push the **root** of that chain
  to the printer; the chain intermediaries are presented by the
  broker during the handshake, and the printer trusts anything that
  chains to the CA at `/usr/bin/make-us.crt`.
- Check cert dates. `openssl x509 -in cert -noout -dates`.
- Check that `server.crt` has the broker's hostname (or IP) in
  `subjectAltName`:
  ```
  openssl x509 -in mosquitto/certs/server.crt -noout -ext subjectAltName
  ```

## Broker logs: "Protocol error: First packet not CONNECT"

That's some other TLS client probing port 8789 (port scanners, health
checks). Ignore unless it's the printer — look at the source IP.

## Broker logs: "Client disconnected: protocol error"

Several minutes between CONNACK and disconnect is often the printer
getting out-of-order on QoS 1 messages. Harmless; it reconnects.

## Printer connected but no telemetry on `/phone/.../notice`

- `maker_app_sample` might have crashed. `adb shell 'ps | grep
  maker_app_sample'`. If missing, `maker_app_daemon.sh` should respawn
  within 5 s.
- Watch the printer's end of things:
  ```
  adb pull /usr/data/log/maker_app.log
  adb pull /usr/data/log/maker_app.log.key
  python3 .../decrypt_maker_app_log.py maker_app.log maker_app.log.key | grep MQTT | tail
  ```

## Bind-mount gone after reboot

Expected — on the v1 rootfs; see `mqtt-persistence-reflash.md`.
The `nvs_app` edit and the staged cert at
`/usr/data/override/make-us.crt` survive reboot; only the bind-mount
over `/usr/bin/make-us.crt` doesn't.
