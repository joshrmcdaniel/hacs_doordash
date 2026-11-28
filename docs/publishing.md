# Publish the bridge image for Home Assistant

Home Assistant's app store reads `repository.yaml` and `addon/config.yaml` from
GitHub. It then pulls the image selected by the app configuration:

```text
ghcr.io/joshrmcdaniel/doordash-bridge:master
```

HACS separately installs the native integration. HACS does not publish or start
the bridge container.

## First publication

1. Push these changes, including `.github/workflows/publish-bridge.yaml`, to `master`.
2. Open the repository's **Actions** tab and select **Build and publish bridge image**.
   The push starts it automatically. Wait for it to succeed: it runs unit/lint
   checks, builds the image, verifies a real upstream CLI download and offline
   cache reuse, then publishes `:master`.
3. Open the GitHub account's **Packages → doordash-bridge → Package settings** and
   set its visibility to **Public**. A public Git repository does not by itself
   guarantee an anonymously pullable container package.
4. Add `https://github.com/joshrmcdaniel/hacs_doordash` to HA's app repositories and
   install **DoorDash Bridge**. If the repository is already present, refresh the
   app store/check for updates.

The workflow uses GitHub's built-in `GITHUB_TOKEN` with `packages: write`.
No DoorDash credentials, MQTT password, or personal GitHub token is needed in CI.
There is no requirement to create a GitHub release for this milestone.

Every successful push build on `master` replaces the rolling `:master` tag.
You can also select **Run workflow** on `master` to publish again, or disable
the publish input for a build/test-only run. Manual runs on other branches do
not publish to this tag.

If HA reports `403` or `denied` while pulling, confirm the **Publish the master
image** step succeeded and the GHCR package is **Public**. If HA still requests
`:0.1.0`, refresh the app store so it reads the updated `version: "master"`.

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

## Updating the rolling image

The app's `version: "master"` selects the Docker tag. It is independent of the
Python package and HACS integration versions, which remain numbered versions.
The image's revision label records the Git commit used for each build.

HA's app update detection compares version strings. Replacing `:master` does
not advertise an update, and restarting the app does not pull a new image.
Installed apps need a manual image refresh until we switch to numbered app tags.
For standalone Docker, run `docker compose -f compose.ghcr.yaml pull` followed
by `docker compose -f compose.ghcr.yaml up -d`.

References: [HA app repositories](https://contributors.home-assistant.io/apps/guides/repository/),
[HA image publication](https://contributors.home-assistant.io/apps/guides/publishing/),
[GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
