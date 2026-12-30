"""Tests for the pure logic in caracal_audio_controller.app.

Run with:
    python3 -m unittest discover -s tests
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from caracal_audio_controller import app  # noqa: E402

HOME = "/home/tester"


class TerminalArgsTest(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {"HOME": HOME})
        self._env.start()
        self.addCleanup(self._env.stop)

    def test_ghostty_uses_equals_form_for_working_directory(self):
        # Ghostty's CLI rejects "--working-directory <path>" (space-separated):
        # it must be "--working-directory=<path>".
        args = app.terminal_args("ghostty", "echo hi")
        self.assertEqual(
            args, ["--working-directory=" + HOME, "-e", "bash", "-lc", "echo hi"]
        )

    def test_ghostty_accepts_full_binary_path(self):
        args = app.terminal_args("/usr/bin/ghostty", "echo hi")
        self.assertEqual(args[0], "--working-directory=" + HOME)

    def test_konsole(self):
        args = app.terminal_args("konsole", "echo hi")
        self.assertEqual(
            args, ["--workdir", HOME, "-e", "bash", "-lc", "echo hi"]
        )

    def test_gnome_terminal_family_uses_double_dash_separator(self):
        for name in ("gnome-terminal", "ptyxis", "mate-terminal"):
            with self.subTest(name=name):
                args = app.terminal_args(name, "echo hi")
                self.assertEqual(
                    args,
                    ["--working-directory", HOME, "--", "bash", "-lc", "echo hi"],
                )

    def test_kgx_omits_e_flag(self):
        args = app.terminal_args("kgx", "echo hi")
        self.assertEqual(
            args, ["--working-directory", HOME, "bash", "-lc", "echo hi"]
        )

    def test_kitty(self):
        args = app.terminal_args("kitty", "echo hi")
        self.assertEqual(
            args, ["--directory", HOME, "bash", "-lc", "echo hi"]
        )

    def test_wezterm(self):
        args = app.terminal_args("wezterm", "echo hi")
        self.assertEqual(
            args, ["start", "--cwd", HOME, "--", "bash", "-lc", "echo hi"]
        )

    def test_xfce4_terminal_quotes_script(self):
        args = app.terminal_args("xfce4-terminal", "echo hi there")
        self.assertEqual(
            args,
            [
                "--working-directory=" + HOME,
                "--command",
                "bash -lc 'echo hi there'",
            ],
        )

    def test_xterm(self):
        args = app.terminal_args("xterm", "echo hi")
        self.assertEqual(
            args, ["-T", app.APP_NAME, "-e", "bash", "-lc", "echo hi"]
        )

    def test_unknown_terminal_falls_back_to_e_flag(self):
        args = app.terminal_args("foot", "echo hi")
        self.assertEqual(args, ["-e", "bash", "-lc", "echo hi"])


class FindTerminalTest(unittest.TestCase):
    def _patch_which(self, available: set[str]):
        return mock.patch(
            "shutil.which", side_effect=lambda name: name if name in available else None
        )

    def test_prefers_ghostty_when_available(self):
        with self._patch_which({"ghostty", "konsole", "xterm"}):
            self.assertEqual(app.find_terminal(), "ghostty")

    def test_falls_through_missing_terminals_in_preference_order(self):
        with self._patch_which({"kitty", "xterm"}):
            self.assertEqual(app.find_terminal(), "kitty")

    def test_uses_terminal_env_when_resolvable(self):
        env = {"TERMINAL": "wezterm"}
        with mock.patch.dict(os.environ, env), self._patch_which({"wezterm", "xterm"}):
            self.assertEqual(app.find_terminal(), "wezterm")

    def test_ignores_terminal_env_pointing_at_missing_binary(self):
        env = {"TERMINAL": "not-a-real-terminal"}
        with mock.patch.dict(os.environ, env), self._patch_which({"xterm"}):
            self.assertEqual(app.find_terminal(), "xterm")

    def test_returns_none_when_nothing_available(self):
        with mock.patch.dict(os.environ, {"TERMINAL": ""}), self._patch_which(set()):
            self.assertIsNone(app.find_terminal())


class ParseCaracalUpdateCheckOutputTest(unittest.TestCase):
    def test_nonzero_exit_reports_unknown_with_first_line(self):
        self.assertEqual(
            app.parse_caracal_update_check_output(1, "boom\nignored"),
            (None, "boom"),
        )

    def test_nonzero_exit_with_empty_output(self):
        self.assertEqual(app.parse_caracal_update_check_output(2, ""), (None, ""))

    def test_empty_output_on_success_means_current(self):
        self.assertEqual(
            app.parse_caracal_update_check_output(0, ""),
            (False, "Caracal OS is current."),
        )

    def test_no_update_markers_mean_current(self):
        for marker in (
            "no upgrade available",
            "no update available",
            "no updates available",
            "already up to date",
            "already up-to-date",
            "system is up to date",
            "system is up-to-date",
            "no changes",
            "no change",
        ):
            with self.subTest(marker=marker):
                result = app.parse_caracal_update_check_output(0, marker)
                self.assertEqual(result, (False, "Caracal OS is current."))

    def test_no_update_marker_matching_is_case_insensitive(self):
        result = app.parse_caracal_update_check_output(0, "System Is Up To Date")
        self.assertEqual(result, (False, "Caracal OS is current."))

    def test_update_markers_mean_update_available(self):
        for output in (
            "Update available: quay.io/example/caracal:1.2.3",
            "Upgraded: caracal-release 1.0-2 -> 1.1-1",
            "total new layers: 3",
        ):
            with self.subTest(output=output):
                result = app.parse_caracal_update_check_output(0, output)
                self.assertEqual(
                    result,
                    (True, "A new Caracal OS version is available. Run Update Caracal OS."),
                )

    def test_unknown_success_output_reports_first_line(self):
        result = app.parse_caracal_update_check_output(0, "\n  \nunexpected line\nmore")
        self.assertEqual(result, (False, "unexpected line"))


class FirstNonemptyLineTest(unittest.TestCase):
    def test_empty_text(self):
        self.assertEqual(app.first_nonempty_line(""), "")

    def test_skips_blank_lines_and_trims(self):
        self.assertEqual(app.first_nonempty_line("\n \n\t hello \nworld"), "hello")

    def test_first_of_several_lines(self):
        self.assertEqual(app.first_nonempty_line("a\nb"), "a")


class CaracalUpdateCheckCommandsTest(unittest.TestCase):
    def test_bootc_precedes_rpm_ostree(self):
        with mock.patch("shutil.which", side_effect=lambda n: "/usr/bin/" + n):
            commands = app.caracal_update_check_commands()
        self.assertEqual(
            commands, [["bootc", "upgrade", "--check"], ["rpm-ostree", "upgrade", "--check"]]
        )

    def test_only_available_backends_listed(self):
        with mock.patch(
            "shutil.which", side_effect=lambda n: "/usr/bin/rpm-ostree" if n == "rpm-ostree" else None
        ):
            commands = app.caracal_update_check_commands()
        self.assertEqual(commands, [["rpm-ostree", "upgrade", "--check"]])

    def test_none_available_gives_empty_list(self):
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(app.caracal_update_check_commands(), [])


class TrayAlertsTest(unittest.TestCase):
    def test_yabridge_alert_stays_when_caracal_updates_disabled(self):
        self.assertEqual(
            app.tray_alerts(True, True, False),
            ["Windows VSTs need yabridge sync"],
        )

    def test_caracal_update_alert_enabled_by_default(self):
        self.assertEqual(
            app.tray_alerts(True, True, True),
            ["Windows VSTs need yabridge sync", "Caracal OS update available"],
        )

    def test_no_alerts(self):
        self.assertEqual(app.tray_alerts(False, False, True), [])


class UjustToggleLabelTest(unittest.TestCase):
    def test_states(self):
        self.assertEqual(app.ujust_toggle_label(None), "…")
        self.assertEqual(app.ujust_toggle_label(True), "ON")
        self.assertEqual(app.ujust_toggle_label(False), "OFF")


class YabridgeFingerprintTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name)
        self.vst3 = self.home / ".wine" / "drive_c" / "Program Files" / "Common Files" / "VST3"
        self._env = mock.patch.dict(os.environ)
        self._env.start()
        self.addCleanup(self._env.stop)
        os.environ["HOME"] = str(self.home)

    def test_missing_vst3_dir_gives_empty_fingerprint(self):
        self.assertEqual(app.yabridge_fingerprint(), ("", 0))
        self.assertEqual(app.read_yabridge_fingerprint(), "")

    def test_counts_vst3_bundles_and_files_and_is_deterministic(self):
        bundle = self.vst3 / "Alpha.vst3" / "Contents" / "x86_64"
        bundle.mkdir(parents=True)
        (bundle / "plugin.so").write_bytes(b"plugin")
        (self.vst3 / "Beta.vst3").mkdir()

        digest, count = app.yabridge_fingerprint()
        self.assertNotEqual(digest, "")
        self.assertEqual(count, 3)  # Alpha.vst3 dir + plugin.so file + Beta.vst3 dir
        self.assertEqual(app.yabridge_fingerprint(), (digest, count))

    def test_ignores_junk_files(self):
        bundle = self.vst3 / "Alpha.vst3"
        bundle.mkdir(parents=True)
        (bundle / "plugin.so").write_bytes(b"plugin")
        digest, _ = app.yabridge_fingerprint()

        # Junk lives at the VST3 root: a parent directory's mtime is part of
        # the hash, so files dropped inside a bundle would change the digest.
        (self.vst3 / "desktop.ini").write_text("junk")
        (self.vst3 / "staging.tmp").write_bytes(b"junk")
        (self.vst3 / ".DS_Store").write_bytes(b"junk")

        self.assertEqual(app.yabridge_fingerprint(), (digest, 2))

    def test_fingerprint_changes_when_a_plugin_file_changes(self):
        bundle = self.vst3 / "Alpha.vst3" / "Contents" / "x86_64"
        bundle.mkdir(parents=True)
        plugin = bundle / "plugin.so"
        plugin.write_bytes(b"v1")
        original, _ = app.yabridge_fingerprint()

        os.utime(plugin, ns=(2_000_000_000_000_000_000, 2_000_000_000_000_000_000))
        changed, count = app.yabridge_fingerprint()

        self.assertNotEqual(changed, original)
        self.assertEqual(count, 2)

    def test_read_uses_xdg_state_home(self):
        state = self.home / "state"
        state.mkdir()
        path = state / "caracal-audio-controller" / "yabridge-vst3.fingerprint"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("  abc123  \n", encoding="utf-8")
        os.environ["XDG_STATE_HOME"] = str(state)
        self.assertEqual(app.read_yabridge_fingerprint(), "abc123")

    def test_read_defaults_to_local_state_without_xdg_state_home(self):
        os.environ.pop("XDG_STATE_HOME", None)
        path = self.home / ".local" / "state" / "caracal-audio-controller" / "yabridge-vst3.fingerprint"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("abc123\n", encoding="utf-8")
        self.assertEqual(app.read_yabridge_fingerprint(), "abc123")


class IconFilenameTest(unittest.TestCase):
    def test_notification_icon(self):
        self.assertEqual(app.icon_filename("notification", "white"), "icon-white-notification.svg")

    def test_normal_icon(self):
        self.assertEqual(app.icon_filename("normal", "black"), "icon-black.svg")


if __name__ == "__main__":
    unittest.main()
