# Minimal wrapper around upstream eclipse-mosquitto. Pin by digest in
# production; use the tag in dev so `docker compose pull` picks up CVE
# fixes while you iterate.
FROM docker.io/library/eclipse-mosquitto:2.0

# Config and certs are injected via bind mounts in docker-compose.yml.
# The entrypoint and listening ports come from the upstream image.
EXPOSE 1883 8789
