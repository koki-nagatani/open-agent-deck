#!/bin/sh
set -eu

project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
output_root="$project_root/dist/macos"
artifact_dir="$output_root/agent-console"
mkdir -p "$output_root"
build_dir=$(mktemp -d "$output_root/.agent-console-build.XXXXXX")
license_dir=$(mktemp -d "$output_root/.agent-console-licenses.XXXXXX")
previous_dir=""
swap_started=0
swap_committed=0

cleanup() {
  cleanup_status=$?
  set +e
  trap - EXIT HUP INT TERM
  if [ "$swap_started" -eq 1 ] && [ "$swap_committed" -eq 0 ] && [ -e "$previous_dir" ]; then
    if [ -e "$artifact_dir" ]; then
      failed_root=$(mktemp -d "$output_root/.agent-console-failed.XXXXXX")
      mv "$artifact_dir" "$failed_root/agent-console"
    fi
    mv "$previous_dir" "$artifact_dir"
  fi
  if [ -n "$build_dir" ] && [ -d "$build_dir" ]; then
    rm -rf -- "$build_dir"
  fi
  if [ -n "$license_dir" ] && [ -d "$license_dir" ]; then
    rm -rf -- "$license_dir"
  fi
  exit "$cleanup_status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

restore_previous() {
  if [ -e "$artifact_dir" ]; then
    failed_root=$(mktemp -d "$output_root/.agent-console-failed.XXXXXX")
    mv "$artifact_dir" "$failed_root/agent-console"
  fi
  if [ -n "$previous_dir" ] && [ -e "$previous_dir" ]; then
    mv "$previous_dir" "$artifact_dir"
  fi
  swap_started=0
}

cd "$project_root"
python_license="$license_dir/PYTHON-3.13.9.txt"
curl --fail --silent --show-error --location \
  https://raw.githubusercontent.com/python/cpython/v3.13.9/LICENSE \
  --output "$python_license"
python_license_sha=$(shasum -a 256 "$python_license" | awk '{print $1}')
if [ "$python_license_sha" != "78b12c3a81360b357002334f0e70ea0e92eebf7a9b358805c03c48484945f3bb" ]; then
  echo "Downloaded Python license did not match the pinned SHA-256" >&2
  exit 1
fi
openssl_license="$license_dir/OPENSSL-3.0.21.txt"
curl --fail --silent --show-error --location \
  https://raw.githubusercontent.com/openssl/openssl/openssl-3.0.21/LICENSE.txt \
  --output "$openssl_license"
openssl_license_sha=$(shasum -a 256 "$openssl_license" | awk '{print $1}')
if [ "$openssl_license_sha" != "7d5450cb2d142651b8afa315b5f238efc805dad827d91ba367d8516bc9d49e7a" ]; then
  echo "Downloaded OpenSSL license did not match the pinned SHA-256" >&2
  exit 1
fi

AGENT_DECK_LICENSE_DIRECTORY="$license_dir" \
uv run \
  --extra device \
  --extra macos \
  --with 'cx-freeze==8.6.4' \
  python "$project_root/scripts/freeze_macos.py" \
  build_exe \
  --build-exe "$build_dir"

if [ ! -x "$build_dir/agent-console" ]; then
  echo "Build did not produce an executable agent-console" >&2
  exit 1
fi
if ! strings "$build_dir/lib/libcrypto.3.dylib" | grep -q 'OpenSSL 3.0.21 '; then
  echo "Standalone OpenSSL runtime did not match licensed version 3.0.21" >&2
  exit 1
fi
uv run python "$project_root/scripts/sanitize_frozen_bytecode.py" "$build_dir"
embedded_private_path=$(find "$build_dir" -type f -name '*.pyc' \
  -exec grep -a -E -l '/Users/|open-agent-deck(-firmware)?-dev' {} + | head -n 1)
if [ -n "$embedded_private_path" ]; then
  echo "Standalone bytecode contains a private build path: $embedded_private_path" >&2
  exit 1
fi

if [ -e "$artifact_dir" ]; then
  previous_dir="$output_root/.agent-console-previous.$$"
  if [ -e "$previous_dir" ]; then
    echo "Cannot preserve previous build: $previous_dir already exists" >&2
    exit 1
  fi
  swap_started=1
  mv "$artifact_dir" "$previous_dir"
fi

if [ -e "$artifact_dir" ]; then
  echo "Artifact destination reappeared during build swap" >&2
  restore_previous
  exit 1
fi
if ! mv "$build_dir" "$artifact_dir"; then
  restore_previous
  exit 1
fi
build_dir=""
if [ ! -x "$artifact_dir/agent-console" ]; then
  echo "Installed artifact is not executable; restoring previous build" >&2
  restore_previous
  exit 1
fi
swap_committed=1
if [ -n "$previous_dir" ] && [ -d "$previous_dir" ] && ! rm -rf -- "$previous_dir"; then
  echo "Warning: old build remains at $previous_dir" >&2
fi

echo "Standalone binary: $artifact_dir/agent-console"
