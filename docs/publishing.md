# Publish the bridge image for Home Assistant

Home Assistant's app store reads `repository.yaml` and `addon/config.yaml` from
GitHub. It then pulls the image selected by the app configuration:

```text
ghcr.io/joshrmcdaniel/doordash-bridge:0.1.0
```

HACS separately installs the native integration. HACS does not publish or start
the bridge container.

## First publication

1. Push these changes, including `.github/workflows/publish-bridge.yaml`, to `main`.
2. Open the repository's **Actions** tab and select **Build and publish bridge image**.
3. Select **Run workflow**, use `main`, and leave **Publish the tested versioned image
   to GHCR** enabled.
4. Wait for the workflow to succeed. It runs unit/lint checks, builds the image,
   verifies a real upstream CLI download and offline cache reuse, then pushes the
   exact version from `addon/config.yaml`.
5. Open the GitHub account's **Packages → doordash-bridge → Package settings** and
   set its visibility to **Public**. A public Git repository does not by itself
   guarantee an anonymously pullable container package.
6. Add `https://github.com/joshrmcdaniel/hacs_doordash` to HA's app repositories and
   install **DoorDash Bridge**. If the repository is already present, refresh the
   app store/check for updates.

The workflow uses GitHub's built-in `GITHUB_TOKEN` with `packages: write`.
No DoorDash credentials, MQTT password, or personal GitHub token is needed in CI.
There is no requirement to create a GitHub release for this milestone.

Normal pushes to `main` build and test without publishing. You can also run the
workflow with the publish input disabled. Publishing is an explicit workflow action.
The workflow refuses to replace an existing version tag.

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

## Version changes

Update the app version, Python package version, bridge `__version__`, and the
standalone `compose.ghcr.yaml` image tag together. For a staged update, publish
the new version from a working branch before merging its app version into `main`.
This keeps Supervisor from advertising an image that is not available yet.

The integration's HACS version can advance independently when its own code changes.

References: [HA app repositories](https://contributors.home-assistant.io/apps/guides/repository/),
[HA image publication](https://contributors.home-assistant.io/apps/guides/publishing/),
[GitHub Container Registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry).
