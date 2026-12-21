# Maintain and release 360-export-server

## GitHub setup

Use feature branches and PRs into `master` after the initial bootstrap. Give squash commits Conventional Commit subjects. Leave Release Please's generated release PR title and branch intact. Enable automatic deletion of merged feature branches.

After the initial source push and a successful CI run, configure a branch ruleset for `master`:

- Require a pull request with zero required approvals.
- Require the GitHub Actions check named **Required**. The PR displays it as **CI / Required**. Select GitHub Actions as its source if the settings UI offers that selection.
- Require branches to be up to date before merging. Block force pushes and branch deletion.
- Enable squash merges and set the default squash subject to the PR title. Leave merge queue disabled.

CI uses GitHub's proposed merge commit and cancels superseded runs for the same PR. Release Please uses its same-repository `release-please--branches--master` branch pattern. Its PR needs native controller builds and Chromium in addition to the ordinary checks. The aggregate job checks the required jobs' actual results, including the expected conditional skips on feature PRs.

Set the repository secret `ACTIONS_PAT` for Release Please, with write access to contents, pull requests and labels on this repository. A PAT lets automated PR opens and updates trigger CI. Configure these branch-restricted Actions environments:

| Environment | Credentials |
| --- | --- |
| `sdk-build` | `SDK_REPO_TOKEN` with read access to Contents on the dedicated private SDK repository |
| `release-publish` | Docker Hub secret `DOCKERHUB_TOKEN` with write access to `0x464e/360-export-server` and variable `DOCKERHUB_USERNAME` |

Restrict both to `master`. Keep private SDK storage private and accessible only to authorized maintainers and the dedicated read-only token. Configure Docker Hub to make versioned tags immutable if your account supports a selective rule for numeric tags and their `-controller` variants. Keep `latest` and `controller` mutable. Do not select immutable rules for rolling tags.

## SDK assets

Confirm vendor permission for hosted CI storage of raw SDK files before uploading. The runtime redistribution terms apply separately to application bundles. Preserve vendor notices, verify terms for both SDKs and review any obligations that accompany their use. [Insta360 SDK EULA](https://www.insta360.com/support/supportcourse?post_id=20734)

Extract the official SDK downloads as described in [building](building.md). Then prepare an empty private output directory:

```sh
python3.12 deploy/release/sdk_inputs.py prepare /private/prepared \
  --linux-amd64-media /private/linux-media \
  --linux-amd64-metadata /private/linux-metadata \
  --windows-x64-media /private/windows-media \
  --windows-x64-metadata /private/windows-metadata
```

The Linux Media SDK archive is an uncompressed tar holding the already-compressed vendor Debian package, headers and supplied notices. This preserves the Docker build interface and avoids compressing the Debian package twice. The metadata tar.gz preserves Linux permissions and links. Windows ZIPs use forward-slash relative paths with `include/`, `lib/` and `bin/` as appropriate. They retain the import libraries, runtime DLLs, media models and notices. SDK demos and the separately distributed Camera SDK are outside these inputs.

Test each prepared platform with `sdk_inputs.py extract PLATFORM ARCHIVES DESTINATION --manifest ARCHIVES/sdk-assets.json`. Build the full Linux image and both Windows ZIPs against the extracted `media` and `metadata` roots. The manifest records the byte lengths and SHA-256 values. Compare selected input files with the original vendor distributions and keep a private provenance record.

Verify the target and use the maintainer's authenticated CLI to upload. For these SDK versions:

```sh
repo=0x464e/360-export-server-sdk
test "$(gh api "repos/$repo" --jq '.full_name + " " + (.private|tostring)')" = "$repo true" || exit 1
gh release create media-sdk-3.2.0 -R "$repo" --target master --draft \
  --title 'Media SDK 3.2.0' --notes 'Approved private application build inputs.'
gh release create metadata-sdk-2.0.2 -R "$repo" --target master --draft \
  --title 'Metadata SDK 2.0.2' --notes 'Approved private application build inputs.'
gh release upload media-sdk-3.2.0 -R "$repo" /private/prepared/media-sdk-3.2.0-*
gh release upload metadata-sdk-2.0.2 -R "$repo" /private/prepared/metadata-sdk-2.0.2-*
```

Download both drafts into a separate private directory and compare their archives against the prepared SHA-256 values before making the SDK releases available in the private repository. Do not replace files under an existing version with different bytes. For a new SDK, update the version keys in the SDK preparation script, affected Docker and bridge inputs, and the checked-in manifest together. GitHub rejects release assets at or above 2 GiB. If a future archive exceeds the limit, define and test exact chunk names and reconstruction in the manifest before uploading.

## Rehearse, stage and publish

1. On `master`, run **Release artifacts** in `controller` mode for an exact commit SHA to test both native Linux controller artifacts without private credentials. Use `rehearse` to also build and check the full image and both Windows ZIPs. Rehearsals finish on the hosted runners. To verify the reusable workflow's SDK secret forwarding, dispatch **Release Please** on `master` with an exact commit SHA. This skips versioning and checks authenticated, checksummed SDK downloads on Linux and Windows without building or staging packages.
2. Let Release Please open or update its release PR. Validate **CI / Required**. For the first release, confirm its version is `0.1.0` and review the generated CHANGELOG. Merge only when authorized.
3. The merge creates a tag pointing to the release commit and a GitHub **draft**. It triggers artifact staging from `master` against that exact tagged commit. Successful build jobs place checksummed, validated application bundles in the draft. The Windows ZIPs use their final filenames. The Docker archives are compressed and split only for draft transfer. No raw SDK build inputs go into the application draft or Actions artifacts.
4. Download the draft with an authorized GitHub CLI account. Verify receipts and SHA-256 values before loading any artifacts. For Docker, concatenate a target's `staged-*.tar.gz.part` files in numeric order and pipe to `docker load`. Use the receipt's image ID and inspect its revision label. Test the actual full image on the native Linux RTX 2070 SUPER with `uv run --locked python tests/compose_smoke.py --full --image IMAGE --fixture /private/staged-copy.insp`. Repeat with a short authorized video where practical. On native Windows RTX 5090, extract both draft ZIPs into private directories with spaces, launch the standalone app, and enroll the worker against an isolated test controller. Process authorized copied fixtures and verify publication, metadata and decode. Use private storage for originals, scratch and evidence. Hosted bridge and synthetic checks cover the package without exercising real GPU rendering.
5. Collect and review the exact corresponding source and notices using the [build guide](building.md#alpine-maintenance-and-corresponding-source) and the draft inventories. Upload the reviewed sources as `corresponding-source-*` assets. Keep required dates, upstream revisions, recipes, downstream patches, dependency source and license notices, with a top-level README mapping sources to the artifact receipts. Run `bash deploy/release/pack-sources.sh REVIEWED_SOURCE_TREE NEW_OUTPUT_DIRECTORY VERSION` to create numbered parts under 2 GiB and compute their checksums. Concatenate the numbered parts and extract with tar. Draft files must be safe to make public, except for the Docker transfer files removed by the workflow.
6. Upload `release-review.json` containing the tagged `commit`, `receipts` (target keys `full-amd64`, `controller-amd64`, `controller-arm64` and `windows-x64`, values are the raw SHA-256 hex of the respective receipt files), `source_assets` (exact asset filenames and SHA-256 hex), and `gpu_validation` (nonempty public result summaries for `linux-rtx-2070-super` and `windows-rtx-5090`). Include `license_reviewed: true` and `security_reviewed: true` as JSON fields after completing those reviews. Keep personal paths, recordings, credentials and private logs out of the review.
7. Dispatch **Release artifacts** from `master` in `publish` mode with the existing release tag. The workflow verifies the review and draft, pushes the exact tested Docker content, verifies the version tags and platform index, and attaches the checksums, image digest inventory and Compose ZIP. It removes the Docker transfer archives, updates rolling tags and publishes the draft.

Use the same tag and `stage` mode to retry packaging. Verified artifact receipts prevent rebuilding completed packages. If a draft upload failed before writing a receipt and its files conflict with a retry, inspect and remove only that target's incomplete draft uploads, then rebuild and review the new bytes. Use `publish` again to recover a registry or final publication failure. The draft's promotion record lets a retry continue after temporary Docker archives have been removed. The workflow verifies existing version tags instead of replacing different content. Transfer tags identify the image config used in the registry push. The published tag mapping is in `release-inventory.json`.

A release tag is the exact source identity. Keep it fixed during recovery. Correct a genuinely defective source release with a subsequent PR and version.

For dependency updates, keep the existing lockfiles in sync and run extended CI. Pin Windows input checksums from publisher records and preserve their release-specific notices. Upgrade Alpine once a newer stable branch supersedes community support, then run both native controller checks and the media metadata tests before shipping the upgrade.
