# Publish the bridge image for Home Assistant

Home Assistant's app store reads `repository.yaml` and `addon/config.yaml` from
the default `master` branch. The app configuration selects:

```text
ghcr.io/joshrmcdaniel/doordash-bridge:0.1.0
```

HACS separately installs the native integration from the GitHub release. HACS
does not publish or start the bridge container.

## Prepare and publish 0.1.0

1. Commit and push the release preparation to `master`, including the workflow,
   numbered app/image configuration, `CHANGELOG.md`, and `RELEASE.md`.
2. Wait for **Build and publish bridge image** to pass on that commit. Branch
   pushes and manual **Run workflow** runs build and check without publishing.
3. Create a GitHub release with tag **v0.1.0** targeting that commit on `master`.
   The plain tag **0.1.0** is also accepted. Use the contents of `RELEASE.md` as
   the release body. A pushed tag or a saved draft alone does not publish an image.
4. Publish the GitHub release. Its `release: published` event checks that the tag
   matches the integration, Python package, bridge, HA app, Dockerfile, and
   Compose versions; builds and verifies the public image; then publishes `:0.1.0`.
5. Wait for that workflow to succeed. Under your GitHub account's
   **Packages → doordash-bridge → Package settings**, ensure visibility is
   **Public** so Home Assistant can pull without registry credentials.
6. Refresh HA's app store and install or update **DoorDash Bridge**. Install or
   update the HACS integration separately and restart Home Assistant.

The workflow uses GitHub's built-in `GITHUB_TOKEN` with `packages: write`.
No DoorDash credentials, MQTT password, or personal GitHub token is needed in CI.
Publication uses the tagged commit, not whichever commit is newest on `master`.

The integration ZIP is optional for manual installation; HACS reads the tagged
integration directory. To prepare release attachments locally, run:

```sh
python3 scripts/package_hacs.py
```

Attach `dist/hacs_doordash-0.1.0.zip` and its `.zip.sha256` file when creating the
release if you want to offer a manual download. These contain only the integration.

## Retrying and troubleshooting

Use **Re-run failed jobs** on the release workflow if publication fails.
An existing image from the same Git commit is kept on reruns; an existing version
from a different commit causes the workflow to stop instead of replacing it.

If HA reports `403` or `denied` while pulling, confirm the **Publish the versioned
image** step succeeded and the GHCR package is **Public**. If HA still requests
`:master`, refresh the app store so it reads `version: "0.1.0"`.

The app version becomes visible from `master` before the release image finishes
building. Wait for publication before attempting installation or an update.

## What is in the image

The public Docker target is `runtime`. It includes Python, the bridge, D-Bus,
GNOME Keyring, and a CLI launcher. The official DoorDash executable is downloaded
directly from DoorDash's GitHub release on first use and stored under `/data/cli`.
The archive URL, version and SHA-256 are pinned in
`doordash_hass/cli_distribution.py`; its license and notices stay with that copy.
No account data is used while building or testing the published image.

The optional `bundled` Docker target is for private/local builds made by
`scripts/prepare_bundle.py`. That helper includes your supplied CLI and removes
the GHCR image reference from the generated local-app config so Supervisor builds
it locally. Those generated contexts remain ignored by Git.

## Later versions

Update `addon/config.yaml`, `custom_components/doordash/manifest.json`,
`pyproject.toml`, `doordash_hass/__init__.py`, the Dockerfile's default
`BUILD_VERSION`, and the image tag in `compose.ghcr.yaml` together. Update the
changelog, release notes, and documentation examples, then publish a matching
GitHub release. Use a new version and tag for changed code.

HA detects numbered app version changes. Standalone Docker users update their
Compose image tag, run `docker compose -f compose.ghcr.yaml pull`, then
`docker compose -f compose.ghcr.yaml up -d`.

References: [HA image publication](https://contributors.home-assistant.io/apps/guides/publishing/),
[GitHub release workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#release),
[HACS releases](https://www.hacs.xyz/docs/publish/integration/#github-releases-optional),
[GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
