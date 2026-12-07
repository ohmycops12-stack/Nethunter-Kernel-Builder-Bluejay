#!/usr/bin/env bash
set -euo pipefail

die() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

usage() {
  printf 'Usage: bash scripts/build.sh [--check | --help]\n'
  printf 'Environment: CONFIGURATION, WORKSPACE_DIR, SYNC_JOBS, BUILD_JOBS\n'
}

[[ $# -le 1 ]] || { usage >&2; exit 1; }
case "${1:-}" in
  --help) usage; exit 0 ;;
  --check|"") ;;
  *) usage >&2; exit 1 ;;
esac

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
configuration="${CONFIGURATION:-$root/repos.json}"
command -v python3 >/dev/null || die "Install Python 3 to read repos.json."
[[ -f "$configuration" ]] || die "Configuration not found: $configuration"

if ! settings="$(python3 - "$configuration" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as source:
        targets = json.load(source)
    if not isinstance(targets, list) or len(targets) != 1:
        raise ValueError("configuration must contain exactly one target")
    target = targets[0]
    manifest = target["manifest"]
    build = target["build"]
    if not (
        target["device"] == "bluejay"
        and manifest["repo"] == "https://android.googlesource.com/kernel/manifest"
        and manifest["branch"] == "android-gs-bluejay-6.1-android16"
        and build["system"] == "kleaf"
        and build["sourceKernel"] is True
        and target["withKernelSU"] is False
    ):
        raise ValueError("unsupported build settings")
except (OSError, ValueError, KeyError, TypeError) as error:
    sys.exit(f"Invalid configuration: {error}")
print(manifest["repo"])
print(manifest["branch"])
PY
)"; then
  die "Expected one Bluejay Android 16 Kleaf target with sourceKernel=true and withKernelSU=false; KernelSU integration is unsupported."
fi
mapfile -t manifest_settings <<< "$settings"
manifest_repo="${manifest_settings[0]}"
manifest_branch="${manifest_settings[1]}"

if [[ "${1:-}" == "--check" ]]; then
  printf 'Configuration valid: Bluejay, stock Android 16, source-built GKI, KernelSU disabled.\n'
  exit 0
fi

for dependency in git python3 repo realpath nproc find; do
  command -v "$dependency" >/dev/null || die "Missing prerequisite: $dependency (see README.md)."
done
[[ "$(uname -s)" == Linux && "$(uname -m)" == x86_64 ]] ||
  die "The upstream prebuilts require an x86_64 Linux build host."

sync_jobs="${SYNC_JOBS:-4}"
build_jobs="${BUILD_JOBS:-$(nproc)}"
[[ "$sync_jobs" =~ ^[1-9][0-9]*$ ]] || die "SYNC_JOBS must be a positive integer."
[[ "$build_jobs" =~ ^[1-9][0-9]*$ ]] || die "BUILD_JOBS must be a positive integer."

workspace="$(realpath -m -- "${WORKSPACE_DIR:-$root/workspace/bluejay}")"
[[ "$workspace" != / && "$workspace" != "$root" ]] ||
  die "Use a dedicated source workspace, not / or the builder repository."
if [[ -d "$workspace" && ! -d "$workspace/.repo" ]]; then
  [[ -z "$(find "$workspace" -mindepth 1 -maxdepth 1 -print -quit)" ]] ||
    die "Workspace is not empty and is not a repo checkout: $workspace"
fi

mkdir -p -- "$workspace"
cd -- "$workspace"

printf 'Syncing %s into %s\n' "$manifest_branch" "$workspace"
repo init -u "$manifest_repo" -b "$manifest_branch"
repo sync -c --no-tags -j"$sync_jobs"
[[ -f build_bluejay.sh ]] || die "Manifest did not provide build_bluejay.sh."

dist="$workspace/out/bluejay/dist"
printf 'Building source GKI and Bluejay modules; distribution: %s\n' "$dist"
bash ./build_bluejay.sh \
  --config=use_source_tree_aosp \
  --jobs="$build_jobs" \
  -- --dist_dir="$dist"

images=("$dist"/Image "$dist"/Image.gz "$dist"/Image.lz4)
found_image=false
for image in "${images[@]}"; do
  if [[ -s "$image" ]]; then
    found_image=true
    break
  fi
done
[[ "$found_image" == true ]] || die "Build produced no nonempty Image, Image.gz, or Image.lz4 in $dist."
repo manifest -r -o "$dist/source-manifest.xml"
printf 'Build complete. Artifacts and resolved source manifest: %s\n' "$dist"
