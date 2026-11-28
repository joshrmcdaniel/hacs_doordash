# DoorDash for Home Assistant

**VERY EARLY DEVELOPMENT, NOT STABLE**

Native Home Assistant entities and read-only voice tools, backed by the official
DoorDash CLI running in a portable MQTT bridge. This is the first implementation
milestone.

```mermaid
flowchart LR
    Voice[Existing conversation agent] --> HA[DoorDash HACS integration]
    HA <-->|state and commands| MQTT[MQTT broker]
    MQTT <--> Bridge[Python bridge + dd-cli]
    Bridge --> DD[DoorDash]
    Bridge --- Keys[Persistent container keyring]
```

The bridge can run on another Docker host or as a local Home Assistant OS app.
HACS installs only Python integration code; it does not ship or execute the CLI
inside Home Assistant Core. The optional app uses the same bridge and MQTT protocol.

This repository also supplies the Home Assistant app repository metadata. Its app
pulls `ghcr.io/joshrmcdaniel/doordash-bridge:master`. Pushes to the `master` branch
build, test, and publish that tag. The GHCR package must be public before installation;
see [publishing the image](docs/publishing.md).
The public image installs the pinned official CLI directly from DoorDash on first
start, verifies its checksum, and caches it in the persistent data volume.

## This milestone

- Native order status, merchant, ETA, active-order count, and last-update sensors.
- Active-order, action-required, and bridge-connectivity indicators.
- Credential/expiry diagnostics, refresh button, and acknowledged polling controls.
- Multiple concurrent orders in one account snapshot; stable account entities.
- Read-only status, restaurant/retail search, menus, and existing-cart previews.
- Extended OpenAI Conversation function adapter and an optional native HA LLM API.
- Docker Secret Service/keyring experiment and exported-token fallback.

Cart changes, fulfillment changes, order submission/cancellation, account changes,
and arbitrary shell execution are outside this milestone. In particular,
`order preview --fulfillment` is blocked because that flag changes the cart.

## Requirements

- Home Assistant **2026.11 or newer**, with its MQTT integration configured.
- MQTT 5 on the bridge for commands; Home Assistant's MQTT client can use 3.1.1 or 5.
- Docker on an **amd64** machine for the supplied CLI distribution.
- Access to the official [DoorDash CLI](https://github.com/doordash-oss/doordash-cli).
  The current adapter uses **v0.2.6**. Published images acquire that version
  automatically; private local builds can use your complete extracted distribution.

Do not install the unrelated `dd-cli` package from PyPI. The official CLI binary
is kept out of Git, HACS and the public image; each installation gets its own copy.

## Install the bridge

For Home Assistant OS, use the [app instructions below](#home-assistant-os-app).
For another Docker host, once the public image is available, use
`compose.ghcr.yaml`. Prepare its configuration and secrets as described below,
then start it with:

```sh
docker compose -f compose.ghcr.yaml up -d
```

To fetch a later `master` build, run `docker compose -f compose.ghcr.yaml pull`
before `up -d`.

For a private local build with your existing CLI, prepare a build context:

```sh
python3 scripts/prepare_bundle.py --cli-dir ./dd-cli-v0.2.6-linux-amd64
cp examples/container.toml config.toml
mkdir -p .secrets
chmod 700 .secrets
```

Edit `config.toml` with your broker, a stable account alias, and topic prefix.
Save the MQTT password in `.secrets/mqtt-password`, readable only by its owner.
Use broker TLS where appropriate. The bridge account needs access to its
`doordash/<account>/...` topics; Home Assistant needs the corresponding access.
Voice responses can contain addresses and cart details, so keep this broker private.

For the prebuilt image, copying `examples/container.toml` to `config.toml` and
creating `.secrets` is sufficient; skip `prepare_bundle.py`. The commands below
use the local-build Compose file. Add `-f compose.ghcr.yaml` after `docker compose`
when using the published image, and omit `--build`.
For the login helper with that image, use
`python3 scripts/container_login.py --compose-file compose.ghcr.yaml`.

Choose an authentication mode:

**Exported token:** set `auth_mode = "token"` and
`token_file = "/run/secrets/dd-cli-token"` in `config.toml`. From a terminal with
your signed-in desktop CLI, save the token locally:

```sh
umask 077
dd-cli export-token > .secrets/dd-cli-token
docker compose up -d --build
```

The bridge re-reads the token file for every command. Replacing it renews access
without changing HA configuration. An exported access token has no refresh token;
use the actual expiry sensor rather than assuming a fixed lifetime.

**Container keyring:** keep `auth_mode = "keyring"`. Create a strong, nonempty
single-line password in `.secrets/keyring-password` with mode `0600`; retain it
separately from the keyring volume. Then:

```sh
docker compose up -d --build
python3 scripts/container_login.py
docker compose exec --user 1000:1000 bridge python /app/scripts/auth_probe.py status
```

The login helper displays the sign-in link and accepts the final browser callback
locally with input hidden. Do not put callback URLs or tokens in chat. A logged-out
bridge stays running and reports authentication errors until sign-in succeeds;
press Refresh orders afterward.

The container creates its own D-Bus session, unlocks a persistent GNOME Keyring,
and drops to UID/GID 1000 before starting services. No host keychain or privileged
container mode is required by the tested setup. Host secret files must be readable
by UID 1000 for commands that re-read them.

**Verified:** image build, keyring unlock, encrypted-store persistence across
restart, packaged CLI startup, real MQTT command/state round trips, and HA Core
2026.11.2 integration tests. **Still to verify:** an authenticated CLI refresh
token surviving recreation and automatic renewal after its real access-token
expiry. See [the auth experiment](docs/auth-experiment.md).

When rebuilding from changed source, generate a new context with `--output`, or
remove only the old generated `build/container` directory first. The bundler
refuses to overwrite an existing directory.

## Install the native integration

For local testing, copy `custom_components/doordash` into
`<HA config>/custom_components/doordash` and restart Home Assistant.
Alternatively, run `python3 scripts/package_hacs.py` and extract the generated
`dist/hacs_doordash-0.1.0.zip` into the HA config directory.

Once this repository is available on GitHub, add
`joshrmcdaniel/hacs_doordash` as a HACS custom repository of type **Integration**,
download DoorDash, and restart Home Assistant. Publishing a GitHub release is not
needed to use a default-branch milestone through HACS.

With the default prefix, the retained discovery message offers a DoorDash account
under **Settings → Devices & services**. Confirm it. For a custom root prefix,
choose **Add integration → DoorDash** and enter the same prefix and account alias.
The integration uses Home Assistant's existing broker connection.

The account's device has polling configuration entities. Values change only after
the bridge applies and acknowledges them, and persist in the bridge data volume.
These saved values override the initial TOML/app interval defaults on restart.
To return to file-defined defaults, stop the bridge and remove only
`/data/bridge/settings.json` from its volume.

## Polling and freshness

| Setting | Default |
| --- | --- |
| Active order status checks | 30 seconds |
| Order discovery / idle checks | 300 seconds |
| Expiry multiplier | 3 |
| Active snapshot lifetime | At most 90 seconds |
| Idle snapshot lifetime | At most 900 seconds |
| Bridge heartbeat / lifetime | 30 / 90 seconds |

The bridge continues history scans while tracking active orders. A newly placed
order may take five minutes to appear, or an explicit refresh. The first poll can
make several status calls while learning which recent orders are terminal.
Intervals are delays after a completed poll; slow service calls add latency.

Home Assistant checks absolute timestamps on arrival and schedules an expiry
timer. Expired data becomes unavailable even if the broker keeps the connection
open. MQTT 5 also expires retained snapshots at the broker. Failed polls and
reconnects never extend old data's lifetime.

Pending checks stop after 10 attempts; general order checks stop after 2,880.
Refresh explicitly resumes checking. An account-gated CLI error stops automatic
polling until refresh/restart. Network failures use bounded backoff.

The history/status field mapping was checked against locally captured completed
orders. Discovery and transitions of a real **in-progress** order still need live
verification. Partial or truncated history is reported in the status attributes;
an incomplete list cannot establish that no other orders exist.

## Voice tools

Enable **read-only voice tools** when adding the account, or in its integration
options. This grants access to reads including saved addresses and existing carts.

For your existing **Extended OpenAI Conversation** agent, merge
[examples/extended-openai-functions.yaml](examples/extended-openai-functions.yaml)
into its Functions option. Add this instruction to its prompt:

> For DoorDash requests, call doordash_load_skill first and follow its instructions.

The loader returns an adapted CLI skill and eligible account IDs. The second tool
sends structured, allowlisted requests through MQTT and returns correlated results.
No additional conversation runtime is needed. Agents supporting HA LLM APIs can
instead select **DoorDash (read only)** alongside their existing tools.

The corresponding response-returning HA actions are `doordash.load_skill` and
`doordash.command`. Example action data, using an entry ID from the skill loader:

```yaml
action: doordash.command
data:
  entry_id: YOUR_DOORDASH_CONFIG_ENTRY_ID
  command: status
  arguments_json: '{}'
response_variable: doordash_result
```

Use `help` with `arguments_json: '{"command":"search"}'` to discover permitted
options on demand. The bridge supplies CLI provenance from `purpose`; DoorDash
may review that intent text. A preview can inspect an existing cart but cannot
create one in this milestone.

## Home Assistant OS app

After the GHCR image has been published and made public:

1. Go to **Settings → Apps → Install app → ⋮ → Repositories**.
2. Add `https://github.com/joshrmcdaniel/hacs_doordash`.
3. Install **DoorDash Bridge** from **DoorDash for Home Assistant**.
4. Configure authentication as described in [the app documentation](addon/DOCS.md)
   and start it. The app obtains MQTT details from Supervisor automatically.
5. Install the native integration through HACS separately, restart HA, and accept
   the discovered DoorDash account.

`repository.yaml` is what makes the URL an app repository. The app's `image` and
`version` select the GHCR image. The HACS entry installs `custom_components/doordash`.
These two installations use the same GitHub repository for different components.
The app currently uses the rolling `master` tag, so later builds need a manual
image refresh; HA cannot detect a new version while that tag stays unchanged.

### Optional local app build

Generate the local app from the same sources and your own CLI distribution:

```sh
python3 scripts/prepare_bundle.py --cli-dir ./dd-cli-v0.2.6-linux-amd64 \
  --app --output ./build/doordash_bridge
```

Copy the generated `doordash_bridge` directory into HA's `local_apps` folder
(`/local_apps` from Terminal & SSH). Refresh the app store's local apps and install
DoorDash Bridge. Set its account/prefix/auth options and save the token or keyring
password at the configured `/share/doordash/...` paths. It obtains MQTT connection
details through the Supervisor's MQTT service. The native HACS integration is
still installed separately. See the [HA local-app guide](https://contributors.home-assistant.io/apps/first-app/).

The wrapper configuration and generated build context are prepared; installing
this wrapper under Supervisor has not yet been tested. Its keyring login needs a
local container shell on the HA host; token mode avoids that initial interactive
step. A convenient app login UI is outside this milestone.

## Development and checks

```sh
python3 -m unittest discover -s tests -v
python3 scripts/verify_containers.py
python3 scripts/verify_public_image.py
```

The second command builds a test image, exercises a private keyring and isolated
Mosquitto broker, and runs integration tests against HA Core 2026.11.2. It uses
invented data, requires Docker, downloads images, and removes its test containers,
network, volume and build context. It saves logs/results in ignored `.test-results`.
Use `--ha-only` to repeat just the HA check. It never signs in to DoorDash or touches
your running HA instance.

`verify_public_image.py` checks the public build separately: it contains no bundled
CLI, downloads and verifies the official archive on first use, and reuses the cache
offline after container recreation. It leaves no test containers or data volumes.

For Python execution outside Docker, install this project with Python 3.11+ and
`pip install -e .`, then use `doordash-hass --config config.toml`. See
`config.example.toml` for host paths. The CLI still needs its supported platform
and either an unlocked desktop keyring or a locally supplied token file.

The [MQTT contract](docs/mqtt-contract.md) documents topics and envelopes. Local
secret files, captured order data, binary distributions, and build outputs are
ignored and excluded from the generated HACS bundle.
