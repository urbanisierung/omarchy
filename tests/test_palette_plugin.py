"""magic palette plugin in palette/omarchy, its marketplace index and the CLI hooks it uses."""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "palette/omarchy"
sys.path.insert(0, str(ROOT / "tools"))
import palette_index  # noqa: E402

# magic: RESERVED_PREFIXES (crates/palette-core/src/modes/mod.rs), link tools,
# bundled kaihuman and plugins/links-example.
TAKEN = set(
    "a c ee eee gr h i k m n o pl pr s t u v w ws y z e l "
    "b p r g gw f x d q j id gh cr dk".split()
)


class Fixture:
    def __init__(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.bin = self.home / "fakebin"
        self.bin.mkdir()
        (self.home / ".config/eee").mkdir(parents=True)
        (self.home / ".config/eee/counts").write_text("a/b 3\nc/d 9\nbroken\n")
        themes = self.home / ".config/omarchy/themes"
        for name in ("nord", "tokyo"):
            (themes / name).mkdir(parents=True)
        (self.home / ".config/omarchy/current").mkdir(parents=True)
        (self.home / ".config/omarchy/current/theme").symlink_to(themes / "nord")
        (self.home / ".config/hypr").mkdir(parents=True)
        (self.home / ".config/hypr/hyprland.lua").write_text(
            'hl.bind("SUPER + Y", hl.dsp.exec_cmd("firefox"), { description = "Browser" })\n'
        )
        (self.home / "p.md").write_text("intro\n## Review #code\nPlease review.\n\nThanks\n## Other\nx\n")
        self.calls = self.home / "calls"
        self.fake(
            "systemd-run",
            'echo "systemd-run $*" >> "$CALLS"',
        )
        self.fake("systemctl", 'echo "systemctl $*" >> "$CALLS"')
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.home / "state"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "OMARCHY_PATH": str(ROOT),
            "OMARCHY_PROMPT_FILES": str(self.home / "p.md"),
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "CALLS": str(self.calls),
        }

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    def talk(self, *messages, caps=()):
        lines = [{"type": "hello", "v": 1, "caps": list(caps)}, *messages, {"type": "shutdown"}]
        out = subprocess.run(
            [sys.executable, str(PLUGIN / "omarchy_palette.py")],
            input="".join(json.dumps(m) + "\n" for m in lines),
            capture_output=True, text=True, env=self.env, cwd=PLUGIN, timeout=30, check=True,
        )
        replies = [json.loads(line) for line in out.stdout.splitlines()]
        self.assertion_ready = replies[0] == {"type": "ready", "v": 1}
        return replies[1:]


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.addCleanup(self.fx.temp.cleanup)

    def query(self, mode, text="", **extra):
        replies = self.fx.talk({"type": "query", "id": 1, "mode": mode, "text": text, **extra})
        self.assertTrue(self.fx.assertion_ready)
        self.assertEqual(len(replies), 1, replies)
        return replies[0]

    def test_every_id_gets_one_answer_and_unknown_requests_are_done(self):
        replies = self.fx.talk(
            {"type": "event", "name": "show"},
            {"type": "cli", "id": 7, "argv": []},
            {"type": "query", "id": 8, "mode": "nope", "text": ""},
            {"type": "preview", "id": 9, "mode": "commands", "item": "commands:0"},
        )
        self.assertEqual([r["type"] for r in replies], ["done"] * 3)
        self.assertEqual([r["id"] for r in replies], [7, 8, 9])

    def test_keybindings_come_from_the_catalog(self):
        rows = self.query("keys")["items"]
        self.assertEqual(rows[0]["title"], "Browser")
        self.assertEqual(rows[0]["copy"], "SUPER + Y")
        [preview] = self.fx.talk({"type": "preview", "id": 2, "mode": "keys", "item": rows[0]["id"]})
        self.assertIn(["command", "firefox"], preview["kv"])

    def test_commands_parse_the_script_list(self):
        rows = self.query("commands")["items"]
        titles = [r["title"] for r in rows]
        self.assertIn("nmcli device wifi list", titles)
        placeholder = next(r for r in rows if "<name>" in r["title"])
        self.assertEqual(placeholder["copy"], placeholder["title"])

    def test_command_with_output_runs_in_a_terminal(self):
        rows = self.query("commands")["items"]
        row = next(r for r in rows if r["title"] == "nmcli device wifi list")
        replies = self.fx.talk(
            {"type": "action", "id": 3, "action": "default", "item": row["id"]}, caps=["terminal"]
        )
        self.assertEqual(replies[0]["do"], "run_terminal")
        self.assertIn("nmcli device wifi list", replies[0]["argv"][-1])
        self.assertEqual(replies[1], {"type": "done", "id": 3})

    def test_prompts_split_on_h2_and_copy_the_body(self):
        rows = self.query("prompts")["items"]
        self.assertEqual([r["title"] for r in rows], ["Review #code", "Other"])
        self.assertEqual(rows[0]["copy"], "Please review.\n\nThanks")

    def test_prompt_files_default_to_the_script_list(self):
        del self.fx.env["OMARCHY_PROMPT_FILES"]
        self.assertEqual(self.query("prompts")["items"], [])

    def test_repos_are_ranked_and_have_sub_views(self):
        rows = self.query("repos")["items"]
        self.assertEqual([r["title"] for r in rows], ["c/d", "a/b"])
        self.assertEqual(rows[0]["url"], "https://github.com/c/d")
        [children] = self.fx.talk({"type": "children", "id": 2, "item": rows[0]["id"]})
        urls = [r["url"] for r in children["items"]]
        self.assertIn("https://github.com/c/d/pulls", urls)
        self.assertIn("https://github.com/c/d/commits/HEAD", urls)

    def test_themes_mark_the_current_one(self):
        rows = self.query("themes")["items"]
        self.assertEqual([r["title"] for r in rows], ["Next theme", "nord", "tokyo"])
        self.assertEqual(rows[1]["badge"]["text"], "current")

    def test_actions_only_answer_root_search_with_text(self):
        self.assertEqual(self.query("actions", "", main=True)["items"], [])
        rows = self.query("actions", "airpods", main=True)["items"]
        self.assertEqual([r["id"] for r in rows], ["actions:airpods"])
        self.assertGreater(len(self.query("actions")["items"]), 5)

    def test_reminder_is_scheduled_through_omarchy_remind(self):
        rows = self.query("remind", "5m tea")["items"]
        self.assertEqual(rows[0]["title"], "Remind me: 5m tea")
        [done] = self.fx.talk({"type": "action", "id": 4, "action": "default", "item": rows[0]["id"]})
        self.assertEqual(done["toast"], "In 5m · tea")
        self.assertIn("--on-active=300", self.fx.calls.read_text())

    def test_bad_reminder_time_is_an_error(self):
        [reply] = self.fx.talk(
            {"type": "action", "id": 5, "action": "default", "item": "remind:new:soon tea"}
        )
        self.assertEqual(reply, {"type": "error", "id": 5, "message": "Invalid time: soon"})

    def test_missing_tool_is_one_error_row(self):
        self.fx.env["PATH"] = str(self.fx.bin)
        reply = self.query("claude")
        self.assertEqual(reply["type"], "error")


class RemindCliTests(unittest.TestCase):
    def test_add_list_cancel(self):
        fx = Fixture()
        self.addCleanup(fx.temp.cleanup)
        script = str(ROOT / "bin/omarchy-remind")
        out = subprocess.run([script, "add", "1h30m", "call", "mom"], env=fx.env,
                             capture_output=True, text=True, check=True).stdout
        rid, display = out.strip().split("\t")
        self.assertEqual(display, "In 1h30m · call mom")
        state = fx.home / "state/omarchy-remind" / rid
        self.assertEqual(state.read_text().splitlines()[1], "call mom")
        fx.fake("systemctl", f'[[ "$*" == *list-units* ]] && echo "omarchy-remind-{rid}.timer x"; true')
        listed = subprocess.run([script, "list"], env=fx.env, capture_output=True, text=True,
                                check=True).stdout
        self.assertTrue(listed.startswith(f"{rid}\t⏰ "), listed)
        self.assertIn("call mom", listed)
        subprocess.run([script, "cancel", rid], env=fx.env, check=True)
        self.assertFalse(state.exists())
        bad = subprocess.run([script, "cancel", "../x"], env=fx.env, capture_output=True)
        self.assertEqual(bad.returncode, 2)


class ThemeNextTests(unittest.TestCase):
    def test_named_theme_is_selected(self):
        fx = Fixture()
        self.addCleanup(fx.temp.cleanup)
        for tool in ("pkill", "makoctl", "hyprctl", "swaybg", "setsid", "notify-send"):
            fx.fake(tool, "true")
        (fx.home / ".config/omarchy/backgrounds/tokyo").mkdir(parents=True)
        (fx.home / ".config/omarchy/backgrounds/tokyo/1.png").write_text("")
        (fx.home / ".config/alacritty").mkdir(parents=True)
        script = str(ROOT / "bin/omarchy-theme-next")
        subprocess.run([script, "tokyo"], env=fx.env, cwd=fx.home, check=True,
                       capture_output=True)
        theme = fx.home / ".config/omarchy/current/theme"
        self.assertEqual(Path(os.readlink(theme)).name, "tokyo")
        background = fx.home / ".config/omarchy/current/background"
        self.assertEqual(Path(os.readlink(background)).name, "1.png")
        bad = subprocess.run([script, "../x"], env=fx.env, cwd=fx.home, capture_output=True)
        self.assertEqual(bad.returncode, 2)


class MarketplaceTests(unittest.TestCase):
    def test_index_is_current(self):
        self.assertEqual(palette_index.main(["--check"]), 0)

    def test_manifest_matches_magic_rules(self):
        meta = tomllib.loads((PLUGIN / "plugin.toml").read_text())
        index = tomllib.loads((ROOT / "palette-index.toml").read_text())
        [entry] = index["plugin"]
        for key in ("name", "version", "summary", "runtime"):
            self.assertEqual(entry[key], meta[key])
        self.assertLessEqual(len(meta["summary"]), 120)
        prefixes = [m["prefix"] for m in meta["mode"]]
        self.assertEqual(len(prefixes), len(set(prefixes)))
        self.assertFalse(TAKEN & set(prefixes))
        for mode in meta["mode"]:
            self.assertRegex(mode["prefix"], r"^[a-z]{1,3}$")
            self.assertRegex(mode["id"], r"^[a-z0-9-]{1,24}$")
        script = (PLUGIN / "omarchy_palette.py").read_text()
        for mode in meta["mode"]:
            self.assertIn(f'"{mode["id"]}": (', script)


if __name__ == "__main__":
    unittest.main()
