import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"
WRAPPER_LINE = "exec ~/.local/share/omarchy/bin/omarchy-hyprland"


def fake(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class Sandbox:
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.fakes = self.root / "fakes"
        self.fakes.mkdir()
        self.log = self.root / "log"
        self.log.touch()
        fake(
            self.fakes / "systemctl",
            'echo "systemctl $*" >> "$LOG"\n'
            '[[ "$2" == cat ]] && exit "${CAT_RC:-0}"\n'
            '[[ "$2" == stop && -n "$STOP_RC" ]] && exit "$STOP_RC"\n'
            "exit 0\n",
        )
        fake(
            self.fakes / "dbus-update-activation-environment",
            'echo "dbus $*" >> "$LOG"\n',
        )
        fake(
            self.fakes / "Hyprland",
            'echo "Hyprland $*" >> "$LOG"\nexit "${HYPR_RC:-0}"\n',
        )
        self.env = {
            **os.environ,
            "PATH": f"{self.fakes}:{os.environ['PATH']}",
            "HOME": str(self.home),
            "LOG": str(self.log),
        }
        self.env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)

    def run(self, script, *args, **extra):
        env = {**self.env, **extra}
        return subprocess.run(
            [str(BIN / script), *args], env=env, capture_output=True, text=True
        )

    def lines(self):
        return self.log.read_text().splitlines()


class SessionUnitTests(unittest.TestCase):
    def test_shim_unit_has_dependency_lines(self):
        text = (ROOT / "config/systemd/user/omarchy-session.target").read_text()
        for line in (
            "BindsTo=graphical-session.target",
            "Wants=graphical-session-pre.target",
            "After=graphical-session-pre.target",
            "PropagatesStopTo=graphical-session.target",
        ):
            self.assertIn(line, text.splitlines())

    def test_no_unit_named_like_hyprlands(self):
        found = [p for p in ROOT.rglob("hyprland-session.target") if ".git" not in p.parts]
        self.assertEqual(found, [])


class SessionStartTests(unittest.TestCase):
    def test_no_hyprland_unit_starts_shim(self):
        sb = Sandbox(self)
        r = sb.run("omarchy-session-start", CAT_RC="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = sb.lines()
        self.assertIn("systemctl --user start omarchy-session.target", log)
        self.assertNotIn("systemctl --user start hyprland-session.target", log)

    def test_hyprland_unit_is_started_and_order_holds(self):
        sb = Sandbox(self)
        r = sb.run("omarchy-session-start", CAT_RC="0")
        self.assertEqual(r.returncode, 0, r.stderr)
        log = sb.lines()
        self.assertFalse(any("omarchy-session" in line for line in log))
        idx = lambda needle: next(i for i, l in enumerate(log) if needle in l)
        self.assertLess(idx("dbus --systemd"), idx("start hyprland-session.target"))
        self.assertLess(idx("start hyprland-session.target"), idx("reset-failed"))
        self.assertLess(idx("reset-failed"), idx("try-restart"))
        self.assertIn(
            "xdg-desktop-portal-hyprland.service xdg-desktop-portal.service",
            log[idx("try-restart")],
        )
        self.assertIn("HYPRLAND_INSTANCE_SIGNATURE", log[idx("dbus")])

    def test_never_stops_or_kills_and_exits_zero_on_failure(self):
        sb = Sandbox(self)
        fake(sb.fakes / "systemctl", 'echo "systemctl $*" >> "$LOG"\nexit 1\n')
        r = sb.run("omarchy-session-start")
        self.assertEqual(r.returncode, 0)
        text = sb.log.read_text()
        self.assertNotIn(" stop", text)
        self.assertNotIn("kill", text)
        script = (BIN / "omarchy-session-start").read_text()
        self.assertNotIn("killall", script)
        self.assertNotRegex(script, r"set -\w*e")


class AutostartTests(unittest.TestCase):
    def test_session_start_is_before_waybar(self):
        text = (ROOT / "default/hypr/autostart.lua").read_text()
        call = 'hl.exec_cmd("~/.local/share/omarchy/bin/omarchy-session-start")'
        self.assertIn(call, text)
        self.assertLess(text.index(call), text.index("waybar"))

    def test_lua_loads(self):
        luac = shutil.which("luac") or shutil.which("luac5.4")
        if not luac:
            self.skipTest("luac missing")
        subprocess.run([luac, "-p", str(ROOT / "default/hypr/autostart.lua")], check=True)


class WrapperTests(unittest.TestCase):
    def test_stop_run_stop_unset_and_exit_code(self):
        sb = Sandbox(self)
        r = sb.run("omarchy-hyprland", "--foo", HYPR_RC="3")
        self.assertEqual(r.returncode, 3)
        log = sb.lines()
        stop = "systemctl --user stop omarchy-session.target hyprland-session.target graphical-session.target"
        self.assertEqual(
            log,
            [
                stop,
                "Hyprland --foo",
                stop,
                "systemctl --user unset-environment WAYLAND_DISPLAY HYPRLAND_INSTANCE_SIGNATURE",
            ],
        )

    def test_stop_failure_does_not_block_start(self):
        sb = Sandbox(self)
        r = sb.run("omarchy-hyprland", STOP_RC="5")
        self.assertEqual(r.returncode, 0)
        self.assertIn("Hyprland ", sb.lines())

    def test_login_line_uses_wrapper_and_portal_packages(self):
        text = (ROOT / "install/hyprlandia.sh").read_text()
        self.assertIn("&& exec ~/.local/share/omarchy/bin/omarchy-hyprland", text)
        for pkg in ("xdg-desktop-portal", "pipewire", "wireplumber"):
            self.assertRegex(text, rf"\b{pkg}\b")


class ConfigTests(unittest.TestCase):
    def test_xdph_conf(self):
        text = (ROOT / "config/hypr/xdph.conf").read_text()
        self.assertIn("custom_picker_binary = @OMARCHY_BIN@/omarchy-share-picker", text)
        self.assertIn("allow_token_by_default = true", text)
        self.assertIn("max_fps = 60", text)
        self.assertFalse((ROOT / "config/hypr/env.conf").exists())

    def test_portals_conf(self):
        text = (ROOT / "config/xdg-desktop-portal/hyprland-portals.conf").read_text()
        self.assertNotIn("RemoteDesktop", text)
        self.assertIn("default = hyprland;gtk", text)
        self.assertIn("org.freedesktop.impl.portal.ScreenCast = hyprland", text)
        self.assertIn("org.freedesktop.impl.portal.Screenshot = hyprland", text)


class SetupTests(unittest.TestCase):
    def prepare(self):
        sb = Sandbox(self)
        h = sb.home
        (h / ".config/hypr").mkdir(parents=True)
        (h / ".config/xdg-desktop-portal").mkdir(parents=True)
        (h / ".local/bin").mkdir(parents=True)
        (h / ".config/hypr/xdph.conf").write_text("screencopy {\n custom_picker_binary = x\n}\n")
        (h / ".config/xdg-desktop-portal/hyprland-portals.conf").write_text(
            "[preferred]\norg.freedesktop.impl.portal.RemoteDesktop = hyprland\n"
        )
        (h / ".bash_profile").write_text(
            "[[ -z $DISPLAY && $(tty) == /dev/tty1 ]] && exec Hyprland\n"
        )
        (h / ".config/hypr/fix-portals.sh").write_text("killall x\n")
        (h / ".config/hypr/fix-screenshare.sh").write_text("restart\n")
        (h / ".local/bin/zoomw").write_text("killall y\n")
        fake(sb.fakes / "hyprland-share-picker", "")
        return sb

    def snapshot(self, home):
        return {
            str(p.relative_to(home)): (p.stat().st_mtime_ns, p.read_bytes())
            for p in home.rglob("*")
            if p.is_file() and ".local/state" not in str(p)
        }

    def test_two_runs_second_is_noop(self):
        sb = self.prepare()
        h = sb.home
        r = sb.run("omarchy-setup-portals")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(
            (h / ".config/hypr/xdph.conf").read_text(),
            (ROOT / "config/hypr/xdph.conf").read_text().replace("@OMARCHY_BIN@", str(BIN)),
        )
        self.assertIn(f"custom_picker_binary = {BIN}/omarchy-share-picker", (h / ".config/hypr/xdph.conf").read_text())
        self.assertIn("restart xdg-desktop-portal-hyprland", sb.log.read_text())
        self.assertEqual(
            (h / ".config/systemd/user/omarchy-session.target").read_text(),
            (ROOT / "config/systemd/user/omarchy-session.target").read_text(),
        )
        self.assertTrue((h / ".bash_profile").read_text().rstrip().endswith(WRAPPER_LINE))
        for gone in (".config/hypr/fix-portals.sh", ".config/hypr/fix-screenshare.sh", ".local/bin/zoomw"):
            self.assertFalse((h / gone).exists(), gone)
        backup = h / ".local/state/omarchy/screenshare-backup"
        names = {p.name for p in backup.iterdir()}
        for n in ("xdph.conf", "hyprland-portals.conf", ".bash_profile", "fix-portals.sh", "fix-screenshare.sh", "zoomw"):
            self.assertIn(n, names)
        self.assertIn("custom_picker_binary", (backup / "xdph.conf").read_text())
        self.assertIn("daemon-reload", sb.log.read_text())
        before = self.snapshot(h)
        sb.log.write_text("")
        r2 = sb.run("omarchy-setup-portals")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(r2.stdout.strip(), "")
        self.assertEqual(self.snapshot(h), before)
        self.assertNotIn("daemon-reload", sb.log.read_text())

    def test_custom_bash_profile_untouched_with_warning(self):
        sb = self.prepare()
        content = "# mine\nexec something-else\n"
        (sb.home / ".bash_profile").write_bytes(content.encode())
        r = sb.run("omarchy-setup-portals")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((sb.home / ".bash_profile").read_bytes(), content.encode())
        self.assertIn(".bash_profile", r.stderr)

    def test_zsh_login_files_rewritten(self):
        for name, line in (
            (".zprofile", "if [[ -z $DISPLAY && $TTY == /dev/tty1 ]]; then exec Hyprland; fi"),
            (".zlogin", "[[ -z $DISPLAY && $(tty) == /dev/tty1 ]] && exec Hyprland"),
        ):
            with self.subTest(name=name):
                sb = self.prepare()
                (sb.home / ".bash_profile").unlink()
                (sb.home / name).write_text("# zsh\n" + line + "\n")
                r = sb.run("omarchy-setup-portals")
                self.assertEqual(r.returncode, 0, r.stderr)
                text = (sb.home / name).read_text()
                self.assertIn(WRAPPER_LINE, text)
                self.assertNotRegex(text, r"exec Hyprland\b")
                self.assertTrue(text.startswith("# zsh\n"))
                self.assertNotIn("login line", r.stderr)
                r2 = sb.run("omarchy-setup-portals")
                self.assertEqual(r2.stdout.strip(), "")

    def test_warns_when_no_login_file_starts_hyprland(self):
        sb = self.prepare()
        (sb.home / ".bash_profile").unlink()
        (sb.home / ".zprofile").write_text("export A=1\n")
        r = sb.run("omarchy-setup-portals")
        self.assertEqual((sb.home / ".zprofile").read_text(), "export A=1\n")
        self.assertIn("omarchy-hyprland", r.stderr)

    def test_start_only_inside_hyprland(self):
        sb = self.prepare()
        sb.run("omarchy-setup-portals")
        self.assertNotIn("systemctl --user start", sb.log.read_text())
        sb2 = self.prepare()
        sb2.run("omarchy-setup-portals", HYPRLAND_INSTANCE_SIGNATURE="abc")
        self.assertRegex(sb2.log.read_text(), r"systemctl --user start (omarchy|hyprland)-session.target")

    def test_warns_without_picker(self):
        sb = self.prepare()
        (sb.fakes / "hyprland-share-picker").unlink()
        r = sb.run("omarchy-setup-portals")
        self.assertIn("hyprland-share-picker", r.stderr)

    def test_zoomw_without_killall_stays(self):
        sb = self.prepare()
        (sb.home / ".local/bin/zoomw").write_text("zoom\n")
        sb.run("omarchy-setup-portals")
        self.assertTrue((sb.home / ".local/bin/zoomw").exists())

    def test_bin_path_with_sed_specials(self):
        sb = self.prepare()
        tree = sb.root / "a&b#c\\d"
        shutil.copytree(ROOT / "config", tree / "config")
        (tree / "bin").mkdir()
        shutil.copy(BIN / "omarchy-setup-portals", tree / "bin")
        shutil.copy(BIN / "omarchy-session-start", tree / "bin")
        r = subprocess.run([str(tree / "bin/omarchy-setup-portals")], env=sb.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"custom_picker_binary = {tree}/bin/omarchy-share-picker", (sb.home / ".config/hypr/xdph.conf").read_text())
        self.assertIn("interrupt", r.stdout)

    def test_restart_helper(self):
        sb = Sandbox(self)
        r = sb.run("omarchy-restart-portals")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(
            sb.lines(),
            ["systemctl --user restart xdg-desktop-portal-hyprland.service xdg-desktop-portal.service"],
        )


class PickerTests(unittest.TestCase):
    def setup_picker(self, magic_rc=None, magic_out="magic-out"):
        sb = Sandbox(self)
        sb.env["PATH"] = f"{sb.fakes}:/usr/bin:/bin"
        fake(sb.fakes / "hyprland-share-picker", 'echo "stock $* $XDPH_X" >> "$LOG"\necho "stock-out"\n')
        if magic_rc is not None:
            fake(
                sb.fakes / "magic-palette",
                f'echo "magic $*" >> "$LOG"\nprintf %s {shlex.quote(magic_out)}\nexit {magic_rc}\n',
            )
        return sb

    def test_success_returns_magic_stdout(self):
        sb = self.setup_picker(0, "[SELECTION]r/x\n")
        r = sb.run("omarchy-share-picker", "a", "b")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "[SELECTION]r/x\n")
        self.assertEqual(sb.lines(), ["magic share-pick a b"])

    def test_cancel_does_not_fall_back(self):
        sb = self.setup_picker(1, "")
        r = sb.run("omarchy-share-picker")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertEqual(len(sb.lines()), 1)

    def test_falls_back_on_2_and_3(self):
        for rc in (2, 3):
            with self.subTest(rc=rc):
                sb = self.setup_picker(rc)
                r = sb.run("omarchy-share-picker", "x", XDPH_X="env")
                self.assertEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "stock-out\n")
                self.assertEqual(sb.lines()[-1], "stock x env")

    def test_falls_back_on_crash_and_junk(self):
        cases = [
            (101, ""),
            (134, ""),
            (137, ""),
            (139, ""),
            (1, "junk\n"),
            (0, "junk only\n"),
        ]
        for rc, out in cases:
            with self.subTest(rc=rc, out=out):
                sb = self.setup_picker(rc, out)
                r = sb.run("omarchy-share-picker", "x")
                self.assertEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "stock-out\n")

    def test_selection_line_only_when_junk_around(self):
        sb = self.setup_picker(0, "junk\n[SELECTION]r/x\nmore\n")
        r = sb.run("omarchy-share-picker")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "[SELECTION]r/x\n")

    def test_falls_back_when_missing(self):
        sb = self.setup_picker()
        r = sb.run("omarchy-share-picker", "x")
        self.assertEqual(r.stdout, "stock-out\n")
        self.assertEqual(sb.lines(), ["stock x "])

    def test_forced_stock(self):
        sb = self.setup_picker(0, "[SELECTION]r/x\n")
        r = sb.run("omarchy-share-picker", OMARCHY_SHARE_PICKER="stock")
        self.assertEqual(r.stdout, "stock-out\n")


class InstallerTests(unittest.TestCase):
    def test_installer_is_small(self):
        text = (ROOT / "install/zzz_window_picker.sh").read_text()
        for bad in ("killall", "cargo", "rustup", "rpm -i", "hyprland.conf"):
            self.assertNotIn(bad, text)
        self.assertIn("omarchy-setup-portals", text)

    def test_setup_migrations(self):
        files = sorted((ROOT / "migrations").glob("*.sh"), key=lambda f: int(f.stem))
        new = [f for f in files if "omarchy-setup-portals" in f.read_text()]
        self.assertGreaterEqual(len(new), 2)
        self.assertEqual(new[-1], files[-1])
        for f in new:
            self.assertRegex(f.name, r"^\d+\.sh$")
            self.assertNotRegex(f.read_text(), r"\bexit\b|set -\w*e")
        for a, b in zip(new, new[1:]):
            self.assertGreater(int(b.stem), int(a.stem))
        self.assertGreater(int(new[-1].stem), 1797580800)
        self.assertEqual(len(new[-1].read_text().splitlines()), 2)

    def test_scripts_parse_picker(self):
        subprocess.run(["bash", "-n", str(BIN / "omarchy-share-picker")], check=True)

    def test_diag_read_only(self):
        text = (BIN / "omarchy-screenshare-diag").read_text()
        for bad in ("restart", "killall", "rm "):
            self.assertNotIn(bad, text)
        for need in ("omarchy-session.target", "hyprctl -j workspaces", "from_repo", "magic share --backend portal --debug"):
            self.assertIn(need, text)

    def test_scripts_parse(self):
        for name in ("omarchy-session-start", "omarchy-hyprland", "omarchy-setup-portals", "omarchy-restart-portals", "omarchy-screenshare-diag"):
            subprocess.run(["bash", "-n", str(BIN / name)], check=True)


if __name__ == "__main__":
    unittest.main()
