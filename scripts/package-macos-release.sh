#!/bin/sh
set -eu

project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
artifact_dir="$project_root/dist/macos/agent-console"
release_dir="$project_root/dist/releases"
version=$(awk -F '"' '/^version = "/ { print $2; exit }' "$project_root/pyproject.toml")

if [ -z "$version" ]; then
  echo "Could not determine the project version" >&2
  exit 1
fi
if [ ! -x "$artifact_dir/agent-console" ] || [ ! -d "$artifact_dir/lib" ]; then
  echo "Standalone artifact is missing; run scripts/build-macos-binary.sh first" >&2
  exit 2
fi

native_hid="$artifact_dir/lib/hid.cpython-313-darwin.so"
if [ ! -f "$native_hid" ]; then
  echo "Standalone artifact is missing its native HID extension" >&2
  exit 2
fi
native_description=$(file "$native_hid")
case "$native_description" in
  *"arm64"*"x86_64"* | *"x86_64"*"arm64"*) architecture="universal2" ;;
  *"arm64"*) architecture="arm64" ;;
  *"x86_64"*) architecture="x86_64" ;;
  *)
    echo "Could not determine the native artifact architecture: $native_description" >&2
    exit 1
    ;;
esac

release_name="open-agent-deck-$version-macos-$architecture"
archive="$release_dir/$release_name.zip"
checksum="$archive.sha256"
if [ -e "$archive" ] || [ -e "$checksum" ]; then
  echo "Release output already exists: $archive" >&2
  exit 2
fi

mkdir -p "$release_dir"
stage_root=$(mktemp -d "$release_dir/.open-agent-deck-release.XXXXXX")
cleanup() {
  cleanup_status=$?
  set +e
  trap - EXIT HUP INT TERM
  rm -rf -- "$stage_root"
  exit "$cleanup_status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

package_root="$stage_root/$release_name"
mkdir -p "$package_root"
cp -R "$artifact_dir" "$package_root/agent-console"
cp "$project_root/scripts/install-macos-binary.sh" "$package_root/install.sh"
cp "$project_root/README.md" "$package_root/README.md"
cp "$project_root/README.ja.md" "$package_root/README.ja.md"
cp "$project_root/LICENSE" "$package_root/LICENSE"
cp "$project_root/NOTICE" "$package_root/NOTICE"
cp "$project_root/THIRD_PARTY_NOTICES.md" "$package_root/THIRD_PARTY_NOTICES.md"
mkdir -p "$package_root/docs/protocol"
for document in \
  AGENT_DECK_DESIGN.md \
  DEPENDENCY_LICENSE_POLICY.md \
  HOST_REFERENCE.md \
  HOST_REFERENCE.ja.md \
  PROVIDER_HOOKS.md \
  PROVIDER_HOOKS.ja.md \
  RELEASING.md \
  RELEASING.ja.md; do
  cp "$project_root/docs/$document" "$package_root/docs/$document"
done
cp "$project_root/docs/protocol/raw-hid-v1.md" \
  "$package_root/docs/protocol/raw-hid-v1.md"
chmod 755 "$package_root/install.sh"

required_files="
$package_root/LICENSE
$package_root/NOTICE
$package_root/THIRD_PARTY_NOTICES.md
$package_root/docs/HOST_REFERENCE.md
$package_root/docs/HOST_REFERENCE.ja.md
$package_root/docs/PROVIDER_HOOKS.md
$package_root/docs/PROVIDER_HOOKS.ja.md
$package_root/docs/protocol/raw-hid-v1.md
$package_root/agent-console/LICENSE
$package_root/agent-console/NOTICE
$package_root/agent-console/THIRD_PARTY_NOTICES.md
$package_root/agent-console/licenses/PYTHON-3.13.9.txt
$package_root/agent-console/licenses/PYYAML-6.0.3.txt
$package_root/agent-console/licenses/PYOBJC-12.2.1.txt
$package_root/agent-console/licenses/HIDAPI-0.15.0-BSD.txt
$package_root/agent-console/licenses/OPENSSL-3.0.21.txt
"
for required_file in $required_files; do
  if [ ! -s "$required_file" ]; then
    echo "Release package is missing required content: $required_file" >&2
    exit 1
  fi
done
unexpected_artifact=$(find "$package_root" \
  \( -name '.DS_Store' -o -name '__pycache__' \) -print -quit)
if [ -n "$unexpected_artifact" ]; then
  echo "Release package contains an unexpected artifact: $unexpected_artifact" >&2
  exit 1
fi

(cd "$stage_root" && /usr/bin/ditto -c -k --norsrc --keepParent \
  "$release_name" "$archive")
archive_sha=$(shasum -a 256 "$archive" | awk '{print $1}')
printf '%s  %s\n' "$archive_sha" "$(basename "$archive")" >"$checksum"

echo "Release archive: $archive"
echo "SHA-256: $archive_sha"
