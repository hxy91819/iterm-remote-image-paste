import importlib.util
import pathlib
import subprocess
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "iterm_remote_image_paste", ROOT / "iterm_remote_image_paste.py"
)
PLUGIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLUGIN)


class ParseSshDestinationTests(unittest.TestCase):
    def test_parses_autossh_tmux_control_command(self):
        command = (
            "autossh -M 0 -tt workbox "
            '"tmux -CC -u new-session -A -s project -c /srv/project"'
        )
        self.assertEqual(PLUGIN.parse_ssh_destination(command), "workbox")

    def test_parses_autossh_with_named_tmux_socket(self):
        command = (
            "autossh -M 0 -tt workbox "
            '"tmux -L agents -CC -u new-session -A -s project '
            '-c /srv/project"'
        )
        self.assertEqual(PLUGIN.parse_ssh_destination(command), "workbox")

    def test_parses_ssh_options_and_user_host(self):
        command = "ssh -p 2222 -i ~/.ssh/work user@example.com tmux -CC"
        self.assertEqual(PLUGIN.parse_ssh_destination(command), "user@example.com")

    def test_parses_attached_option_argument(self):
        self.assertEqual(
            PLUGIN.parse_ssh_destination("ssh -p2222 host.example"),
            "host.example",
        )

    def test_rejects_non_ssh_command(self):
        self.assertIsNone(PLUGIN.parse_ssh_destination("tmux -CC attach"))

    def test_rejects_shell_metacharacters_in_destination(self):
        self.assertIsNone(PLUGIN.parse_ssh_destination("ssh 'host;touch /tmp/x'"))


class RemotePathTests(unittest.TestCase):
    def test_rejects_parent_traversal(self):
        with self.assertRaises(ValueError):
            PLUGIN.validate_remote_dir("../images")

    def test_upload_script_uses_private_home_directory(self):
        script = PLUGIN.remote_upload_script(
            ".cache/iterm-remote-image-paste", "paste-123.png", 7
        )
        self.assertTrue(script.startswith("set -eu;"))
        self.assertIn("umask 077", script)
        self.assertIn('dir="$HOME"/', script)
        self.assertIn('cat > "$dest"', script)
        self.assertIn("-mmin +10080", script)
        self.assertIn("-name 'paste-*.png'", script)

    def test_zero_retention_disables_cleanup(self):
        script = PLUGIN.remote_upload_script(
            ".cache/iterm-remote-image-paste", "paste-123.png", 0
        )
        self.assertNotIn("find ", script)

    def test_rejects_negative_retention(self):
        with self.assertRaises(ValueError):
            PLUGIN.remote_upload_script(
                ".cache/iterm-remote-image-paste", "paste-123.png", -1
            )


class PngTests(unittest.TestCase):
    def test_accepts_png_under_limit(self):
        data = PLUGIN.PNG_SIGNATURE + b"payload"
        self.assertEqual(PLUGIN.validate_png(data, 1024), data)

    def test_rejects_non_png(self):
        self.assertIsNone(PLUGIN.validate_png(b"not png", 1024))

    def test_rejects_oversized_png(self):
        data = PLUGIN.PNG_SIGNATURE + b"payload"
        with self.assertRaises(ValueError):
            PLUGIN.validate_png(data, 8)


class HotkeyTests(unittest.TestCase):
    def test_matches_exact_cmd_shift_v(self):
        self.assertTrue(
            PLUGIN.matches_hotkey(
                "v",
                {"command", "shift"},
                "v",
                ["command", "shift"],
                ["option", "control"],
            )
        )

    def test_rejects_ordinary_typing(self):
        self.assertFalse(
            PLUGIN.matches_hotkey(
                "a",
                set(),
                "v",
                ["command", "shift"],
                ["option", "control"],
            )
        )

    def test_rejects_v_without_required_modifiers(self):
        self.assertFalse(
            PLUGIN.matches_hotkey(
                "v",
                set(),
                "v",
                ["command", "shift"],
                ["option", "control"],
            )
        )

    def test_rejects_forbidden_modifier(self):
        self.assertFalse(
            PLUGIN.matches_hotkey(
                "v",
                {"command", "shift", "option"},
                "v",
                ["command", "shift"],
                ["option", "control"],
            )
        )


class UploadTests(unittest.TestCase):
    @mock.patch.object(PLUGIN.subprocess, "run")
    def test_upload_streams_png_and_returns_remote_path(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=b"/home/test/.cache/iterm-remote-image-paste/paste.png",
            stderr=b"",
        )
        config = dict(PLUGIN.DEFAULTS)
        path = PLUGIN.upload_png(
            "/usr/bin/ssh",
            "workbox",
            config,
            PLUGIN.PNG_SIGNATURE + b"payload",
        )
        self.assertTrue(path.startswith("/home/test/"))
        args, kwargs = run.call_args
        self.assertEqual(args[0][0], "/usr/bin/ssh")
        self.assertIn("BatchMode=yes", args[0])
        self.assertEqual(kwargs["input"], PLUGIN.PNG_SIGNATURE + b"payload")

    @mock.patch.object(PLUGIN.subprocess, "run")
    def test_upload_rejects_remote_failure(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=255, stdout=b"", stderr=b"permission denied"
        )
        with self.assertRaisesRegex(RuntimeError, "permission denied"):
            PLUGIN.upload_png(
                "/usr/bin/ssh",
                "workbox",
                dict(PLUGIN.DEFAULTS),
                PLUGIN.PNG_SIGNATURE + b"payload",
            )


if __name__ == "__main__":
    unittest.main()
