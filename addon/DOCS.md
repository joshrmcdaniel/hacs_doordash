# Setup

Install Mosquitto and configure Home Assistant's MQTT integration first. Install
the DoorDash HACS integration from the same repository and restart HA.

## Authentication

For initial token authentication, export a token using your signed-in desktop
CLI and save it locally. Copy it to `/share/doordash/dd-cli-token` on HA. Set
`auth_mode` to `token` in this app's options. The directory and file must be
readable by UID 1000; keep the file private. Never enter a token in a repository,
issue, or voice conversation. Replace the file when the token expires.

For experimental keyring authentication, use `auth_mode: keyring`, save a strong
single-line unlock password at `keyring_password_file`, and sign in to the CLI
from a local container shell as UID 1000. See the repository's
[authentication experiment](https://github.com/joshrmcdaniel/hacs_doordash/blob/master/docs/auth-experiment.md).
Encrypted keyring persistence is tested; automatic renewal still needs a real
expiry test. The app does not yet provide a browser login UI.

## Start and connect

Keep a stable `account` alias and `root_prefix` (defaults `personal`, `doordash`).
Start the app. Its first start downloads the official CLI from GitHub and verifies
a pinned SHA-256; later starts reuse the copy in `/data/cli`. Internet access to
GitHub release assets is needed for this initial download, and to DoorDash for reads.

Accept the discovered account under Settings → Devices & services. For a custom
root prefix, manually add the DoorDash integration with that prefix/account.

The app gets its broker details from Supervisor. There are no MQTT credentials to
copy into its options. Active polling defaults to 30 seconds, idle discovery to
300 seconds. Settings changed through the HA device override startup defaults.

Only amd64 is supported by the pinned official Linux CLI distribution.
