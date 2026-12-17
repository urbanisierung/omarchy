import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/omarchy-github-approve"


class GithubApproveTests(unittest.TestCase):
    def test_waybar_config(self):
        cfg = json.loads((ROOT / "config/waybar/config").read_text())
        mod = cfg["custom/github-approve"]
        # Next to the clock, where it is seen.
        self.assertEqual(cfg["modules-center"], ["clock", "custom/github-approve"])
        self.assertNotIn("custom/github-approve", cfg["modules-right"])
        self.assertEqual(mod["return-type"], "json")
        self.assertEqual(mod["interval"], 300)
        self.assertIsInstance(mod["signal"], int)
        # Waybar starts from Hyprland's autostart, whose PATH has no omarchy bin dir: a bare
        # command name is "not found" there and the module silently disappears.
        script = "$HOME/.local/share/omarchy/bin/omarchy-github-approve"
        self.assertEqual(mod["exec"], script)
        self.assertEqual(mod["on-click"], script + " open")
        self.assertEqual(mod["on-click-right"], script + " sync")

    def test_css_has_pending(self):
        css = (ROOT / "config/waybar/style.css").read_text()
        for cls in ("none", "pending", "error"):
            self.assertIn(f"#custom-github-approve.{cls}", css)

    def run_script(self, magic_body=None):
        with tempfile.TemporaryDirectory() as home:
            if magic_body:
                b = Path(home, ".local/bin")
                b.mkdir(parents=True)
                m = b / "magic"
                m.write_text("#!/bin/bash\n" + magic_body)
                m.chmod(0o755)
            env = {"HOME": home, "PATH": "/usr/bin:/bin"}
            return subprocess.run(
                [str(SCRIPT)], env=env, capture_output=True, text=True
            )

    def test_missing_magic(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {"text": ""})

    def test_stderr_logged(self):
        with tempfile.TemporaryDirectory() as home:
            b = Path(home, ".local/bin")
            b.mkdir(parents=True)
            m = b / "magic"
            m.write_text("#!/bin/bash\necho 'gh: not logged in' >&2\necho '{\"text\":\"x\",\"class\":\"error\"}'\n")
            m.chmod(0o755)
            env = {"HOME": home, "PATH": "/usr/bin:/bin"}
            r = subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True)
            self.assertEqual(json.loads(r.stdout)["class"], "error")
            self.assertEqual(r.stderr, "")
            log = Path(home, ".local/state/omarchy/github-approve.log").read_text()
            self.assertIn("not logged in", log)

    def test_passthrough(self):
        line = '{"text":"■","class":"pending","tooltip":"1 PR","alt":"pending"}'
        r = self.run_script(f"echo '{line}'")
        self.assertEqual(json.loads(r.stdout)["class"], "pending")


if __name__ == "__main__":
    unittest.main()
