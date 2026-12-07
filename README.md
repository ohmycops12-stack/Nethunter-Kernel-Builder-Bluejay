# Pixel 6a (Bluejay) Android 16 kernel builder

Build the Google Pixel 6a (`bluejay`, GS101, ARM64) kernel and vendor modules
using Google's Android 16 kernel manifest and Kleaf/Bazel build system.
This repository contains build automation, not the kernel source itself.

**Status:** the configuration and helper have offline tests; a complete kernel
build and device boot test have not been performed for this migration.
This is a stock-source starting point, **not a NetHunter-patched kernel**.
KernelSU integration is not implemented; leave `withKernelSU` set to `false`.

## Repository layout

- `repos.json`: supported device, manifest branch, and build settings.
- `scripts/build.sh`: shared local/CI sync and build helper.
- `.github/workflows/build.yml`: manually triggered GitHub Actions build.
- `tests/test_build.py`: offline helper tests with mocked sync/build commands.
- `workspace/bluejay/`: generated source checkout and outputs (Git-ignored).
- `README_cn.md`: legacy documentation, not the Android 16 procedure.
- `.assets/`, `images/`, `NetHunter_bluejay/`: legacy assets/placeholders;
  build outputs are not written there.

## Configuration

`repos.json` contains exactly one supported target:

- Device: `bluejay` (Pixel 6a, not Pixel 6/6 Pro or Pixel 7).
- Manifest repository: `https://android.googlesource.com/kernel/manifest`.
- Manifest branch: `android-gs-bluejay-6.1-android16`.
- Kernel generation: Linux 6.1 / `android14-6.1` GKI for stock Android 16.
  The `android14` in the GKI version does not mean an Android 14 ROM target.
- Build system: `kleaf`; `sourceKernel: true`.
- KernelSU: `false`.

The helper deliberately validates this supported combination. The old
`kernelSource`, `toolchains`, `params`, and `extraParams` schema is no longer
used. Google's manifest supplies the matching kernel projects, vendor modules,
compiler prebuilts, and Bazel tooling; do not select a standalone Clang version.
Adding another device, branch, prebuilt-only mode, or KernelSU requires updating
and validating the helper as well as the configuration.

## Local build

### Prerequisites

Use an x86_64 Linux host with Bash, Python 3, Git, Google's `repo` tool,
and the packages below. Ubuntu 24.04 is the CI baseline. Kali/Debian package
names are similar, but those distributions have not been build-tested.
Under WSL2, use the Linux filesystem (for example `~/`), not `/mnt/c`.

The complete multi-repository checkout, prebuilts, and build intermediates
require substantial disk space and RAM. Budget at least 100 GB of free disk
and preferably 16–32 GB RAM as planning estimates, not verified minimums.
The initial sync and build may take hours and require internet access.

On Ubuntu/Debian-based hosts, install dependencies:

```bash
sudo apt-get update
sudo apt-get install -y \
  bc bison build-essential ca-certificates curl flex git \
  libelf-dev libssl-dev python3 repo rsync unzip zip zstd
```

If your distribution does not package `repo`, follow Google's
[repo installation instructions](https://source.android.com/docs/setup/download/downloading#installing-repo)
and ensure `repo` is on `PATH`. Run the build as your normal user, not root.
The helper does not install packages automatically.

### Validate without downloading sources

From this repository's root:

```bash
bash scripts/build.sh --check
python3 -m unittest discover -s tests -v
```

`--check` and the offline tests need only Bash and Python 3.
Neither command downloads sources, compiles the kernel, or contacts a device.

### Sync and build

```bash
bash scripts/build.sh
```

The helper:

1. Validates `repos.json` and checks the build host and prerequisites.
2. Initializes the official manifest in `workspace/bluejay/`.
3. Runs `repo sync -c --no-tags` to fetch the source tree and toolchains.
4. Runs the manifest-provided `build_bluejay.sh` with
   `--config=use_source_tree_aosp`, explicitly compiling the GKI from source
   instead of using the upstream default prebuilt GKI.
5. Passes `-- --dist_dir=...` to collect distribution files in
   `workspace/bluejay/out/bluejay/dist/`.
6. Requires a nonempty `Image`, `Image.gz`, or `Image.lz4`, then saves a
   resolved `source-manifest.xml` alongside the artifacts.

To use a larger disk or reduce resource use:

```bash
WORKSPACE_DIR="$HOME/bluejay-android16" SYNC_JOBS=4 BUILD_JOBS=4 \
  bash scripts/build.sh
```

- `WORKSPACE_DIR`: dedicated empty directory or an existing `repo` workspace;
  defaults to this repository's `workspace/bluejay/`. Relative paths are
  resolved from your current directory.
- `SYNC_JOBS`: concurrent sync jobs; default `4`.
- `BUILD_JOBS`: Bazel job limit; default host CPU count.
- `CONFIGURATION`: optional configuration file path; defaults to this
  repository's `repos.json`. Relative paths use your current directory.

Repeated runs reuse the checkout and build cache, but also synchronize to the
latest manifest branch state. Preserve source edits before rerunning. The
branch is moving, not a reproducibility pin; the resolved manifest records
the synced project revisions for the build.

## GitHub Actions build

1. Fork this repository.
2. Push the updated configuration, helper, tests, and workflow to your fork.
3. Open **Actions → Build kernels → Run workflow** and select that branch.
4. Inspect the validation, source sync, and Kleaf build logs.
5. Download `bluejay-android16-<run number>` from the successful run's
   **Artifacts** section. Artifacts are retained for seven days.

The workflow uses the same helper, Ubuntu 24.04, and four sync/build jobs.
It fails if no supported kernel image is produced or no artifact files exist.
Standard GitHub-hosted runners may lack sufficient disk, RAM, or build time
for this full Pixel source build. If resource checks/logs show exhaustion,
use a suitably provisioned runner or build locally; this automation does not
delete preinstalled runner tools to reclaim space.

## Outputs and device compatibility

The distribution directory contains the files emitted by the upstream Bluejay
target and `source-manifest.xml`. Depending on the upstream revision, these can
include kernel images, device-tree artifacts, modules, and boot-related images.
Not every possible image format is guaranteed. This helper checks for a kernel
image, not for a complete, boot-tested flashable image set.

**A successful build is not a compatibility or flashing guarantee.**

- Match the source revision/kernel ABI and vendor modules to the installed
  stock Android 16 build. One moving manifest branch is not proof of
  compatibility with every Android 16 OTA/security patch.
- Pixel 6a's upstream prebuilt vendor ramdisk may not match your installed
  platform. Before packaging/flashing a full vendor boot image, follow Google's
  instructions to use the matching factory-image ramdisk. On supported newer
  builds, Google's alternative procedure updates only the DTB/DLKM portions.
- The helper does not extract a factory ramdisk, unlock a bootloader, modify
  verification settings, package a NetHunter installer, or flash anything.
- No NetHunter patches, HID/adapter feature enablement, or KernelSU installer
  are applied. Those need separate, version-compatible integration and tests.

Use Google's [Pixel kernel build and flashing guide](https://source.android.com/docs/setup/build/building-pixel-kernels)
for platform matching, ramdisk preparation, and device-specific deployment.
Keep matching [factory images](https://developers.google.com/android/images)
and a recovery path before making any device changes.

## Troubleshooting

- **Configuration rejected:** use the new single-target schema; KernelSU and
  prebuilt-only GKI mode are unsupported. Do not reuse the legacy examples.
- **Missing `repo` or another command:** install prerequisites and check `PATH`.
- **Workspace is not empty:** choose a dedicated directory; the helper refuses
  to initialize over unrelated files.
- **Sync/network failure:** fix connectivity, check the manifest branch, and
  rerun. `repo` normally resumes already downloaded projects.
- **Out of memory or disk space:** move to a larger Linux filesystem or host;
  reduce `BUILD_JOBS`. A low job count alone may not resolve RAM limits.
- **Missing build entrypoint or image:** inspect the upstream manifest/build
  logs. The helper intentionally reports an error rather than empty success.
- **Build succeeds but device does not boot:** stop and verify the exact
  platform revision, kernel/module ABI, and vendor ramdisk. Offline tests
  cannot establish device compatibility.

## References

- [Google Pixel kernel build guide](https://source.android.com/docs/setup/build/building-pixel-kernels)
- [Bluejay Android 16 manifest](https://android.googlesource.com/kernel/manifest/+/refs/heads/android-gs-bluejay-6.1-android16/)
- [Kleaf documentation](https://android.googlesource.com/kernel/build/+/refs/heads/main/kleaf/README.md)
- [License](LICENSE)
