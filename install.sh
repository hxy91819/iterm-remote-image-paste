#!/bin/sh
set -eu

project_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
scripts_dir="$HOME/Library/Application Support/iTerm2/Scripts"
autolaunch_dir="$scripts_dir/AutoLaunch"
backup_dir="$scripts_dir/Backups"
config_dir="$HOME/.config/iterm-remote-image-paste"
target="$autolaunch_dir/iterm_remote_image_paste.py"

mkdir -p "$autolaunch_dir" "$config_dir"

if [ -e "$target" ] && ! cmp -s "$project_dir/iterm_remote_image_paste.py" "$target"; then
  mkdir -p "$backup_dir"
  backup="$backup_dir/iterm_remote_image_paste.py.$(date +%Y%m%d%H%M%S)"
  cp "$target" "$backup"
  printf 'Backed up existing plugin to %s\n' "$backup"
fi

cp "$project_dir/iterm_remote_image_paste.py" "$target"

if [ ! -e "$config_dir/config.json" ]; then
  cp "$project_dir/config.example.json" "$config_dir/config.json"
fi

printf 'Installed %s\n' "$target"
printf '%s\n' 'Next: enable iTerm2 Python API and restart iTerm2 once.'
printf '%s\n' 'Default shortcut: Cmd+Shift+V'
