# Container authentication experiment

There are three separate claims to test:

1. A Linux Secret Service works in the container and persists encrypted secrets.
2. The actual DoorDash CLI saves an authenticated session with a refresh token and
   reads it after container recreation.
3. A successful DoorDash read renews the same access token after its real expiry.

The automated container suite has verified the first claim and that the packaged
CLI's local auth command runs. Claims two and three need a real sign-in. Merely
unlocking a keyring or observing `has_refresh_token: true` does not prove renewal.

## Isolate the test

Generate `build/container` as described in the README. Save a nonempty single-line
keyring password in `.secrets/keyring-password` with permission `0600`.

```sh
docker compose -f compose.keyring.yaml up -d --build
python3 scripts/container_login.py --experiment
docker compose -f compose.keyring.yaml exec --user 1000:1000 keyring \
  python /app/scripts/auth_probe.py baseline
```

This container has no bridge polling or MQTT dependency. The local login helper
passes the callback over stdin, never as a shell argument or chat message. The
probe checks credential source and refresh-token presence without printing a token.
Its baseline contains only source/expiry/boolean metadata, saved inside the volume.

## Persistence

```sh
docker compose -f compose.keyring.yaml up -d --force-recreate
docker compose -f compose.keyring.yaml exec --user 1000:1000 keyring \
  python /app/scripts/auth_probe.py status
```

Expect the same source and expiry, with `has_refresh_token: true`. Retain the named
volume and the same unlock password. Do not use `down -v`, which removes the volume.

The bridge deliberately removes `DD_CLI_ACCESS_TOKEN` from keyring-mode children;
otherwise that variable would mask saved credentials. The shared D-Bus socket is
inside this container. `docker exec` commands must use UID/GID 1000, matching the
Secret Service owner. For direct `dd-cli` commands use `env -u HOME -u
DD_CLI_ACCESS_TOKEN` so they resolve the service user's actual home and saved state.

## Renewal

Wait until the baseline's actual `expires_at`; leave the isolated container idle.
Do not change the machine clock, re-login, import a new token, or trigger other
service reads. Then:

```sh
docker compose -f compose.keyring.yaml exec --user 1000:1000 keyring \
  python /app/scripts/auth_probe.py renewal
```

The probe checks the baseline deadline, makes one read-only history request, then
requires a later access-token expiry and a successful response. It refuses to
claim success if the credential had already changed before the test.

If the keyring cannot save a refresh token, or renewal fails, use exported-token
mode. Surface authentication failure in HA and renew the token locally. There is
no assumed refresh endpoint or background browser login.

The regular bridge and experiment intentionally use separate named volumes. To
use the bridge, sign in there with `python3 scripts/container_login.py` rather than
mounting one encrypted store into two concurrently running keyring daemons.
