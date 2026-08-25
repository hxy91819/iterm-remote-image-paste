#!/usr/bin/env python3
"""Upload a macOS clipboard image and paste its remote path into iTerm2."""

import asyncio
import fcntl
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import time
import traceback


APP_NAME = "iterm-remote-image-paste"
CONFIG_PATH = os.path.expanduser("~/.config/%s/config.json" % APP_NAME)
LOG_PATH = os.path.expanduser("~/Library/Logs/%s.log" % APP_NAME)
LOCK_PATH = os.path.expanduser("~/.cache/%s/plugin.lock" % APP_NAME)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

DEFAULTS = {
    "fallback_host": None,
    "capture_cmd_shift_v": True,
    "remote_dir": ".cache/iterm-remote-image-paste",
    "retention_days": 7,
    "max_image_bytes": 20 * 1024 * 1024,
    "connect_timeout_seconds": 10,
    "ssh_path": None,
    "pngpaste_path": None,
}

SSH_EXECUTABLES = {"ssh", "autossh"}
SSH_OPTIONS_WITH_ARGUMENT = {
    "-B",
    "-b",
    "-c",
    "-D",
    "-E",
    "-e",
    "-F",
    "-I",
    "-i",
    "-J",
    "-L",
    "-l",
    "-m",
    "-O",
    "-o",
    "-P",
    "-p",
    "-Q",
    "-R",
    "-S",
    "-W",
    "-w",
}
AUTOSSH_OPTIONS_WITH_ARGUMENT = SSH_OPTIONS_WITH_ARGUMENT | {"-M"}
SAFE_DESTINATION = re.compile(r"^[A-Za-z0-9_.:@%+\-\[\]]+$")
SAFE_REMOTE_COMPONENT = re.compile(r"^[A-Za-z0-9._-]+$")


def log(message):
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception:
        pass


def load_config(path=CONFIG_PATH):
    config = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as handle:
            loaded = json.load(handle)
        if not isinstance(loaded, dict):
            raise ValueError("configuration root must be an object")
        config.update(loaded)
    except FileNotFoundError:
        pass
    except Exception as exc:
        log("configuration error; using defaults: %s" % exc)

    config["remote_dir"] = validate_remote_dir(config["remote_dir"])
    config["max_image_bytes"] = positive_int(
        config["max_image_bytes"], "max_image_bytes"
    )
    config["retention_days"] = nonnegative_int(
        config["retention_days"], "retention_days"
    )
    config["connect_timeout_seconds"] = positive_int(
        config["connect_timeout_seconds"], "connect_timeout_seconds"
    )
    if not isinstance(config["capture_cmd_shift_v"], bool):
        raise ValueError("capture_cmd_shift_v must be true or false")
    return config


def positive_int(value, name):
    if isinstance(value, bool):
        raise ValueError("%s must be a positive integer" % name)
    parsed = int(value)
    if parsed <= 0:
        raise ValueError("%s must be a positive integer" % name)
    return parsed


def nonnegative_int(value, name):
    if isinstance(value, bool):
        raise ValueError("%s must be a non-negative integer" % name)
    parsed = int(value)
    if parsed < 0:
        raise ValueError("%s must be a non-negative integer" % name)
    return parsed


def validate_remote_dir(value):
    if not isinstance(value, str) or not value:
        raise ValueError("remote_dir must be a non-empty relative path")
    if value.startswith("/"):
        raise ValueError("remote_dir must be relative to the remote home directory")
    components = value.split("/")
    if any(
        part in ("", ".", "..") or not SAFE_REMOTE_COMPONENT.fullmatch(part)
        for part in components
    ):
        raise ValueError("remote_dir contains an unsafe path component")
    return value


def split_command_line(command_line):
    try:
        return shlex.split(command_line)
    except ValueError:
        return command_line.split()


def parse_ssh_destination(command_line):
    """Extract the destination from an ssh or autossh command line."""
    tokens = split_command_line(command_line or "")
    executable_index = None
    executable = None
    for index, token in enumerate(tokens):
        name = os.path.basename(token)
        if name in SSH_EXECUTABLES:
            executable_index = index
            executable = name
            break
    if executable_index is None:
        return None

    options_with_argument = (
        AUTOSSH_OPTIONS_WITH_ARGUMENT
        if executable == "autossh"
        else SSH_OPTIONS_WITH_ARGUMENT
    )
    index = executable_index + 1
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            index += 1
            break
        if token.startswith("-"):
            option = token[:2]
            if token in options_with_argument:
                index += 2
            elif option in options_with_argument and len(token) > 2:
                index += 1
            else:
                index += 1
            continue
        break

    if index >= len(tokens):
        return None
    destination = tokens[index]
    return destination if SAFE_DESTINATION.fullmatch(destination) else None


def discover_executable(configured, name, candidates):
    if configured:
        expanded = os.path.expanduser(configured)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
        raise ValueError(
            "configured %s executable is not usable: %s" % (name, expanded)
        )
    found = shutil.which(name)
    if found:
        return found
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def read_clipboard_png(pngpaste_path, max_bytes):
    if pngpaste_path:
        try:
            result = subprocess.run(
                [pngpaste_path, "-"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=10,
                check=False,
            )
            if result.returncode == 0 and result.stdout:
                return validate_png(result.stdout, max_bytes)
        except Exception as exc:
            log("pngpaste failed, trying AppleScript: %s" % exc)

    temp_handle = tempfile.NamedTemporaryFile(
        prefix="iterm-remote-image-paste-", suffix=".png", delete=False
    )
    temp_path = temp_handle.name
    temp_handle.close()
    escaped_path = temp_path.replace("\\", "\\\\").replace('"', '\\"')
    script = (
        "set pngData to (the clipboard as «class PNGf»)\n"
        'set fp to open for access POSIX file "%s" with write permission\n'
        "set eof fp to 0\n"
        "write pngData to fp\n"
        "close access fp" % escaped_path
    )
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
        )
        if result.returncode != 0:
            return None
        with open(temp_path, "rb") as handle:
            data = handle.read(max_bytes + 1)
        return validate_png(data, max_bytes)
    except Exception as exc:
        log("AppleScript clipboard read failed: %s" % exc)
        return None
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


def validate_png(data, max_bytes):
    if not data or not data.startswith(PNG_SIGNATURE):
        return None
    if len(data) > max_bytes:
        raise ValueError(
            "clipboard image is too large (%d bytes; maximum %d)"
            % (len(data), max_bytes)
        )
    return data


def matches_hotkey(keycode, modifiers, expected_keycode, required, forbidden):
    """Return true only for the exact configured key and modifier set."""
    if keycode != expected_keycode:
        return False
    return all(modifier in modifiers for modifier in required) and not any(
        modifier in modifiers for modifier in forbidden
    )


def remote_upload_script(remote_dir, filename, retention_days):
    validate_remote_dir(remote_dir)
    retention_days = nonnegative_int(retention_days, "retention_days")
    if not SAFE_REMOTE_COMPONENT.fullmatch(filename):
        raise ValueError("unsafe remote filename")
    quoted_dir = shlex.quote(remote_dir)
    quoted_filename = shlex.quote(filename)
    script = (
        'set -eu; umask 077; dir="$HOME"/%s; mkdir -p -- "$dir"; '
        'dest="$dir"/%s; cat > "$dest"; ' % (quoted_dir, quoted_filename)
    )
    if retention_days:
        retention_minutes = retention_days * 24 * 60
        script += (
            "find \"$dir\" -type f -name 'paste-*.png' "
            "-mmin +%d -exec rm -f -- {} +; " % retention_minutes
        )
    return script + 'printf "%s" "$dest"'


def upload_png(ssh_path, destination, config, png):
    if not destination or not SAFE_DESTINATION.fullmatch(destination):
        raise ValueError("unsafe or missing SSH destination")
    filename = "paste-%s-%s.png" % (
        time.strftime("%Y%m%d-%H%M%S"),
        secrets.token_hex(6),
    )
    script = remote_upload_script(
        config["remote_dir"], filename, config["retention_days"]
    )
    result = subprocess.run(
        [
            ssh_path,
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=%d" % config["connect_timeout_seconds"],
            destination,
            script,
        ],
        input=png,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=config["connect_timeout_seconds"] + 15,
        check=False,
    )
    if result.returncode != 0:
        error = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(
            "SSH upload failed: %s" % (error or "exit %d" % result.returncode)
        )
    remote_path = result.stdout.decode("utf-8", "strict")
    if not remote_path.startswith("/") or "\n" in remote_path or "\r" in remote_path:
        raise RuntimeError("remote host returned an invalid upload path")
    return remote_path


async def run_in_thread(function, *args):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, function, *args)


def run_plugin():
    import iterm2

    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    lock_handle = open(LOCK_PATH, "a+", encoding="utf-8")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another plugin instance is already running; exiting")
        lock_handle.close()
        return
    lock_handle.seek(0)
    lock_handle.truncate()
    lock_handle.write(str(os.getpid()))
    lock_handle.flush()

    async def main(connection):
        config = load_config()
        ssh_path = discover_executable(config.get("ssh_path"), "ssh", ["/usr/bin/ssh"])
        pngpaste_path = discover_executable(
            config.get("pngpaste_path"),
            "pngpaste",
            ["/opt/homebrew/bin/pngpaste", "/usr/local/bin/pngpaste"],
        )
        if not ssh_path:
            raise RuntimeError("ssh executable not found")

        app = await iterm2.async_get_app(connection)

        async def paste_for_session(session):
            try:
                command_line = await session.async_get_variable("commandLine") or ""
                destination = parse_ssh_destination(command_line)
                if not destination:
                    destination = config.get("fallback_host")
                if not destination:
                    log(
                        "paste failed: no SSH destination; commandLine=%r"
                        % command_line
                    )
                    return

                png = await run_in_thread(
                    read_clipboard_png,
                    pngpaste_path,
                    config["max_image_bytes"],
                )
                if not png:
                    log(
                        "paste ignored: clipboard does not contain a PNG-compatible image"
                    )
                    return

                remote_path = await run_in_thread(
                    upload_png, ssh_path, destination, config, png
                )
                await session.async_send_text(remote_path)
                log(
                    "paste succeeded: host=%s bytes=%d path=%s"
                    % (destination, len(png), remote_path)
                )
            except Exception:
                log("paste failed:\n%s" % traceback.format_exc())

        @iterm2.RPC
        async def paste_remote_image(session_id):
            session = app.get_session_by_id(session_id)
            if session is None:
                log("paste ignored: iTerm2 session %r was not found" % session_id)
                return
            await paste_for_session(session)

        async def monitor_cmd_shift_v():
            pattern = iterm2.KeystrokePattern()
            pattern.keycodes = [iterm2.Keycode.ANSI_V]
            pattern.required_modifiers = [
                iterm2.Modifier.COMMAND,
                iterm2.Modifier.SHIFT,
            ]
            pattern.forbidden_modifiers = [
                iterm2.Modifier.OPTION,
                iterm2.Modifier.CONTROL,
            ]
            async with iterm2.KeystrokeFilter(connection, [pattern]):
                async with iterm2.KeystrokeMonitor(connection) as monitor:
                    log("Cmd+Shift+V monitor registered")
                    last_trigger = 0.0
                    while True:
                        keystroke = await monitor.async_get()
                        if not matches_hotkey(
                            keystroke.keycode,
                            keystroke.modifiers,
                            iterm2.Keycode.ANSI_V,
                            [iterm2.Modifier.COMMAND, iterm2.Modifier.SHIFT],
                            [iterm2.Modifier.OPTION, iterm2.Modifier.CONTROL],
                        ):
                            continue
                        now = time.monotonic()
                        if now - last_trigger < 0.5:
                            continue
                        last_trigger = now
                        window = app.current_terminal_window
                        if window is None or window.current_tab is None:
                            log("paste ignored: no current terminal window")
                            continue
                        session = window.current_tab.current_session
                        if session is None:
                            log("paste ignored: no current terminal session")
                            continue
                        await paste_for_session(session)

        await paste_remote_image.async_register(connection)
        log("RPC registered")
        if config["capture_cmd_shift_v"]:
            await monitor_cmd_shift_v()
        else:
            await asyncio.Future()

    iterm2.run_forever(main)


if __name__ == "__main__":
    run_plugin()
