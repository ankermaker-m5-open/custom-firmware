FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install deps directly; keep the image minimal.
COPY pyproject.toml ./
RUN pip install \
      "fastapi>=0.110" \
      "uvicorn[standard]>=0.29" \
      "pydantic>=2.6" \
      "pydantic-settings>=2.2" \
      "python-multipart>=0.0.9" \
      "paho-mqtt>=2.0" \
      "pycryptodome>=3.20" \
      "httpx>=0.27" \
      "websockets>=12.0"

COPY backend ./backend
COPY scripts ./scripts

EXPOSE 8443
CMD ["uvicorn", "backend.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8443", \
     "--ssl-certfile", "/certs/server.crt", \
     "--ssl-keyfile",  "/certs/server.key"]
