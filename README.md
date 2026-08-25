# iTerm Remote Image Paste

Paste a macOS clipboard image into a CLI running on a remote Linux host in
iTerm2, including panes managed by iTerm2's tmux integration (`tmux -CC`).

The plugin saves the clipboard image as PNG, uploads it over SSH, and inserts
the remote absolute path into the focused terminal pane. It does not press
Enter.

## Why this is an iTerm2 Python plugin

iTerm2 exposes keystroke actions and the focused tmux pane through its Python
API. A Go or Rust helper would still need a Python or AppleScript bridge to
reach that API. The transfer itself uses the system `ssh` executable, so the
plugin has no third-party Python dependencies.

## Requirements

- macOS and iTerm2 3.3 or newer
- iTerm2 Python API enabled
- SSH key authentication or another non-interactive SSH setup
- Optional: `pngpaste` (`brew install pngpaste`). An AppleScript fallback is
  included.

The remote host does not need a desktop session, clipboard service, Python, or
an installed helper.

## Install

```sh
./install.sh
```

Then enable the API in iTerm2:

1. Open **Settings → General → Magic**.
2. Enable **Python API**.
3. Restart iTerm2 once so the AutoLaunch script starts.

By default the plugin intercepts `Cmd+Shift+V` itself, so no iTerm2 key binding
is required. Copy an image, focus Codex or Claude Code in the remote pane, and
press `Cmd+Shift+V`.

If you prefer an explicit iTerm2 key binding, set `capture_cmd_shift_v` to
`false` and add:

| Setting | Value |
|---|---|
| Keyboard shortcut | Your preferred shortcut |
| Action | `Invoke Script Function` |
| Function call | `paste_remote_image(session_id: id)` |

The inserted path looks like:

```text
/home/user/.cache/iterm-remote-image-paste/paste-20260825-151234-a1b2c3d4e5f6.png
```

## Configuration

The installer creates this file if it does not exist:

```text
~/.config/iterm-remote-image-paste/config.json
```

When iTerm2 cannot recover the SSH destination from a tmux integration
session, set `fallback_host` to an SSH config alias:

```json
{
  "fallback_host": "workbox",
  "capture_cmd_shift_v": true,
  "remote_dir": ".cache/iterm-remote-image-paste",
  "retention_days": 7,
  "max_image_bytes": 20971520,
  "connect_timeout_seconds": 10
}
```

`ssh` and `autossh` command lines are detected. `fallback_host` is especially
useful when iTerm2 exposes only the synthetic tmux pane command instead of the
outer SSH command.

## Security and cleanup

- Remote files are created under the remote user's home directory with umask
  `077`.
- Generated names contain a timestamp and random suffix.
- The plugin never invokes a remote shell with clipboard-derived text.
- Images larger than the configured limit are rejected.
- Each successful upload removes plugin-generated `paste-*.png` files older
  than `retention_days` from the same private directory. The default is 7 days;
  set it to 0 to disable automatic cleanup.

Logs are written to:

```text
~/Library/Logs/iterm-remote-image-paste.log
```

## Development

```sh
python3 -m unittest discover -s tests -v
```

## License

MIT
