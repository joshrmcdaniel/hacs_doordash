# DoorDash for Home Assistant 0.1.0

The first release of an unofficial Home Assistant integration for viewing your
DoorDash order status and using read-only voice tools. This is an early
development milestone.

## Included

- Native order status, merchant, ETA, active-order count, connectivity, and
  authentication entities, with adjustable polling and a refresh button.
- MQTT discovery and expiry handling so stale order data becomes unavailable.
- A portable Docker bridge that can run on Home Assistant OS or another host.
- Read-only status, search, menus, cart inspection, and existing cart previews
  through HA's LLM API or Extended OpenAI Conversation.
- Exported-token authentication and an experimental persistent container keyring.

## Requirements

- Home Assistant Core **2026.11 or newer**, with MQTT configured.
- An MQTT broker supporting **MQTT 5** for bridge commands.
- An **amd64** machine for the bridge.
- Approved access to the official **DoorDash CLI** and your own account credentials.

The bridge downloads CLI **v0.2.6** directly from DoorDash on first start, verifies
its pinned checksum, and caches it in its persistent data volume.

## Install

Install **DoorDash** through HACS using `joshrmcdaniel/hacs_doordash` as a custom
repository of type **Integration**, select `0.1.0`, and restart Home Assistant.

Install the bridge separately: add the same repository URL to the Home Assistant
app store and install **DoorDash Bridge**, or use the supplied `compose.ghcr.yaml`
on another Docker host. Configure authentication before starting it.

The matching image is:

```text
ghcr.io/joshrmcdaniel/doordash-bridge:0.1.0
```

Image publication starts when the GitHub release is published. Wait for **Build
and publish bridge image** to succeed before installing or updating the app.

[Installation and authentication instructions](https://github.com/joshrmcdaniel/hacs_doordash#install-the-bridge)

## Upgrade from the master build

- In HACS, select the `0.1.0` release and restart HA. Use **Redownload** if HACS
  does not offer an update from the earlier development installation.
- For the HA app, refresh the app store and update **DoorDash Bridge** from
  `master` to `0.1.0` after the versioned image is available.
- For standalone Docker, use this version's `compose.ghcr.yaml`, then run:

```sh
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d
```

Keep your existing account alias, topic prefix, and persistent data volume when
updating. Device attribution now identifies the community maintainer.

## Current limitations

Cart changes, checkout, order placement, and cancellation are not supported.
There is no browser login interface in the HA app yet.

Encrypted keyring persistence has been tested. An authenticated refresh token
surviving container recreation and renewing after expiry still needs verification.
Exported access tokens must be replaced when they expire.

Order fields have been checked against completed orders. Discovery and transitions
of a real in-progress order still need live verification.

[Full changelog](https://github.com/joshrmcdaniel/hacs_doordash/blob/master/CHANGELOG.md)
