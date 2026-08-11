#!/bin/sh
set -eu

usage() {
  cat <<'EOF'
Usage: install-macos-binary.sh [--source DIRECTORY] [--force-link]

Install the Open Agent Deck standalone runtime into the current user's
Application Support directory and expose agent-console through ~/.local/bin.

  --source DIRECTORY  Standalone artifact directory to install
  --force-link        Preserve and replace an existing unrelated CLI entry
EOF
}

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source_dir=""
force_link=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --source)
      if [ "$#" -lt 2 ]; then
        echo "--source requires a directory" >&2
        exit 2
      fi
      source_dir=$2
      shift 2
      ;;
    --force-link)
      force_link=1
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      echo "unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ -z "$source_dir" ]; then
  repository_artifact="$script_dir/../dist/macos/agent-console"
  release_artifact="$script_dir/agent-console"
  if [ -x "$repository_artifact/agent-console" ]; then
    source_dir=$repository_artifact
  elif [ -x "$release_artifact/agent-console" ]; then
    source_dir=$release_artifact
  else
    echo "standalone artifact was not found; pass --source DIRECTORY" >&2
    exit 2
  fi
fi
source_dir=$(CDPATH= cd -- "$source_dir" 2>/dev/null && pwd) || {
  echo "standalone artifact directory does not exist: $source_dir" >&2
  exit 2
}
if [ ! -x "$source_dir/agent-console" ] || [ ! -d "$source_dir/lib" ]; then
  echo "invalid standalone artifact: expected executable and lib directory" >&2
  exit 2
fi

home_dir=${HOME:?HOME must be set}
install_parent=${AGENT_DECK_INSTALL_PARENT:-"$home_dir/Library/Application Support/Open Agent Deck"}
runtime_dir="$install_parent/bin"
cli_directory=${AGENT_DECK_CLI_DIRECTORY:-"$home_dir/.local/bin"}
cli_path="$cli_directory/agent-console"
cli_backup="$cli_directory/agent-console.before-standalone"
runtime_executable="$runtime_dir/agent-console"

link_is_managed=0
if [ -L "$cli_path" ] && [ "$(readlink "$cli_path")" = "$runtime_executable" ]; then
  link_is_managed=1
elif [ -e "$cli_path" ] || [ -L "$cli_path" ]; then
  if [ "$force_link" -ne 1 ]; then
    echo "CLI entry already exists: $cli_path" >&2
    echo "Re-run with --force-link to preserve and replace it." >&2
    exit 2
  fi
  if [ -e "$cli_backup" ] || [ -L "$cli_backup" ]; then
    echo "CLI backup already exists: $cli_backup" >&2
    exit 2
  fi
fi

mkdir -p "$install_parent" "$cli_directory"
stage_dir=$(mktemp -d "$install_parent/.bin-install.XXXXXX")
previous_dir=""
runtime_swap_started=0
transaction_committed=0
link_backup_moved=0
link_replaced=0
link_temp=""

cleanup() {
  cleanup_status=$?
  set +e
  trap - EXIT HUP INT TERM
  if [ "$transaction_committed" -eq 0 ]; then
    if [ -n "$link_temp" ] && [ -L "$link_temp" ]; then
      rm -- "$link_temp"
    fi
    if [ "$link_backup_moved" -eq 1 ] && {
      [ -e "$cli_backup" ] || [ -L "$cli_backup" ]
    }; then
      if [ -e "$cli_path" ] || [ -L "$cli_path" ]; then
        failed_link_root=$(mktemp -d "$cli_directory/.agent-console-failed.XXXXXX")
        mv "$cli_path" "$failed_link_root/agent-console"
      fi
      mv "$cli_backup" "$cli_path"
    elif [ "$link_replaced" -eq 1 ] && [ "$link_is_managed" -eq 0 ]; then
      rm -f -- "$cli_path"
    fi
    if [ "$runtime_swap_started" -eq 1 ]; then
      if [ -e "$runtime_dir" ]; then
        failed_runtime_root=$(mktemp -d "$install_parent/.bin-failed.XXXXXX")
        mv "$runtime_dir" "$failed_runtime_root/bin"
      fi
      if [ -n "$previous_dir" ] && [ -e "$previous_dir" ]; then
        mv "$previous_dir" "$runtime_dir"
      fi
    fi
  fi
  if [ -n "$stage_dir" ] && [ -d "$stage_dir" ]; then
    rm -rf -- "$stage_dir"
  fi
  exit "$cleanup_status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

/usr/bin/ditto --norsrc --noextattr "$source_dir" "$stage_dir"
find "$stage_dir" -name .DS_Store -type f -delete
if [ ! -x "$stage_dir/agent-console" ] || [ ! -d "$stage_dir/lib" ]; then
  echo "copied standalone runtime failed validation" >&2
  exit 1
fi

if [ -e "$runtime_dir" ]; then
  previous_dir="$install_parent/.bin-previous.$$"
  if [ -e "$previous_dir" ]; then
    echo "runtime backup already exists: $previous_dir" >&2
    exit 1
  fi
  runtime_swap_started=1
  mv "$runtime_dir" "$previous_dir"
fi
if [ -e "$runtime_dir" ]; then
  echo "runtime destination reappeared during install" >&2
  exit 1
fi
runtime_swap_started=1
mv "$stage_dir" "$runtime_dir"
stage_dir=""
if [ ! -x "$runtime_executable" ]; then
  echo "installed runtime is not executable" >&2
  exit 1
fi

link_temp="$cli_directory/.agent-console-link.$$"
if [ -e "$link_temp" ] || [ -L "$link_temp" ]; then
  echo "temporary CLI link already exists: $link_temp" >&2
  exit 1
fi
ln -s "$runtime_executable" "$link_temp"
if [ "$link_is_managed" -eq 0 ] && { [ -e "$cli_path" ] || [ -L "$cli_path" ]; }; then
  link_backup_moved=1
  mv "$cli_path" "$cli_backup"
fi
mv -f "$link_temp" "$cli_path"
link_replaced=1
link_temp=""
if [ ! -x "$cli_path" ]; then
  echo "installed CLI link is not executable" >&2
  exit 1
fi

transaction_committed=1
if [ -n "$previous_dir" ] && [ -d "$previous_dir" ] && ! rm -rf -- "$previous_dir"; then
  echo "Warning: old runtime remains at $previous_dir" >&2
fi

echo "Open Agent Deck runtime installed at: $runtime_dir"
echo "CLI link installed at: $cli_path"
if [ "$link_backup_moved" -eq 1 ]; then
  echo "Previous CLI entry preserved at: $cli_backup"
fi
