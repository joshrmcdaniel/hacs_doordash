FROM python:3.12-slim-bookworm AS base

ARG BUILD_VERSION=master
ARG BUILD_REVISION=local
LABEL org.opencontainers.image.source="https://github.com/joshrmcdaniel/hacs_doordash" \
    org.opencontainers.image.title="DoorDash Bridge" \
    org.opencontainers.image.description="Read-only DoorDash bridge for Home Assistant" \
    org.opencontainers.image.version="${BUILD_VERSION}" \
    org.opencontainers.image.revision="${BUILD_REVISION}" \
    io.hass.name="DoorDash Bridge" \
    io.hass.description="Read-only dd-cli MQTT bridge" \
    io.hass.type="addon" \
    io.hass.arch="amd64" \
    io.hass.version="${BUILD_VERSION}"

ENV PYTHONUNBUFFERED=1 \
    XDG_DATA_HOME=/data/keyring \
    XDG_CONFIG_HOME=/data/config \
    XDG_RUNTIME_DIR=/run/doordash \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/run/doordash/bus \
    PYTHON_KEYRING_BACKEND=keyring.backends.SecretService.Keyring

RUN apt-get update \
    && apt-get install -y --no-install-recommends dbus gnome-keyring libsecret-tools ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home bridge

ENV PATH=/opt/dd-cli:$PATH
WORKDIR /app
COPY pyproject.toml /app/
COPY doordash_hass/ /app/doordash_hass/
RUN pip install --no-cache-dir .
COPY container/dd-cli /usr/local/bin/dd-cli
RUN chmod +x /usr/local/bin/dd-cli
COPY scripts/auth_probe.py /app/scripts/auth_probe.py
ENTRYPOINT ["python", "-m", "doordash_hass.container"]

# Optional private/local build from scripts/prepare_bundle.py.
FROM base AS bundled
COPY vendor/dd-cli/ /opt/dd-cli/
RUN chmod +x /opt/dd-cli/dd-cli

# Default published image: acquire the pinned upstream CLI in /data on first use.
# The upstream executable and account credentials are not image layers.
FROM base AS runtime
