#!/usr/bin/env python3
"""omarchy: magic palette plugin (protocol v1, JSON lines on stdin/stdout, logs on stderr).

Every mode reuses the scripts in the omarchy checkout ($OMARCHY_PATH, default
~/.local/share/omarchy) as its data source, so the wofi menus and the palette
always show the same thing.
"""
import json
import os
import re
import runpy
import shlex
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
CAPS = set()
_CACHE = {}


def root():
    return Path(os.environ.get("OMARCHY_PATH") or HOME / ".local/share/omarchy")


def binpath(name):
    return root() / "bin" / name


def send(msg):
    sys.stdout.write(json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n")
    sys.stdout.flush()


def log(text):
    print(text, file=sys.stderr, flush=True)


def spawn(argv):
    """Start a program detached from the plugin (it may outlive it)."""
    subprocess.Popen(
        [str(a) for a in argv],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def in_terminal(command):
    """Run a shell command in a terminal and keep it open until Enter."""
    script = f"{command}; echo; read -rp 'Press Enter to close...'"
    if "terminal" in CAPS:
        send({"type": "effect", "do": "run_terminal", "argv": ["bash", "-c", script]})
    else:
        spawn([os.environ.get("TERMINAL", "ghostty"), "-e", "bash", "-c", script])


def cached(key, ttl, load):
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = load()
    _CACHE[key] = (time.monotonic(), value)
    return value


def words_match(text, *fields):
    hay = " ".join(f or "" for f in fields).casefold()
    return all(w in hay for w in text.casefold().split())


# --- keybindings (bin/omarchy-show-keybindings --json, tools/keybindings.py) ---


def load_keybindings():
    out = subprocess.run(
        [sys.executable, str(binpath("omarchy-show-keybindings")), "--json"],
        capture_output=True, text=True, timeout=8,
    )
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or "omarchy-show-keybindings failed")
    return json.loads(out.stdout)["bindings"]


def keybinding_rows(_text):
    rows = []
    for i, b in enumerate(cached("keys", 30, load_keybindings)):
        keys = b.get("keys", "")
        where = " · ".join(x for x in (b.get("category"), b.get("submap")) if x)
        rows.append({
            "id": str(i),
            "title": b.get("description") or keys,
            "subtitle": f"{keys}  ·  {where}" if where else keys,
            "copy": keys,
            "preview": True,
        })
    return rows


def keybinding_preview(item):
    b = cached("keys", 30, load_keybindings)[int(item)]
    kv = [["keys", b.get("keys", "")], ["category", b.get("category", "")]]
    for field in ("submap", "context", "command", "action", "status"):
        if b.get(field):
            kv.append([field, str(b[field])])
    kv.append(["source", f"{b.get('source', '')}:{b.get('line', '')}"])
    return {"format": "kv", "text": "", "kv": kv}


# --- commands (COMMANDS_JSON in bin/omarchy-show-commands) ---


def load_commands():
    text = binpath("omarchy-show-commands").read_text()
    match = re.search(r"COMMANDS_JSON='(\[.*?\])'", text, re.DOTALL)
    return json.loads(match[1]) if match else []


def command_rows(_text):
    rows = []
    for i, c in enumerate(load_commands()):
        row = {"id": str(i), "title": c["cmd"], "subtitle": c.get("desc", "")}
        if "<" in c["cmd"]:  # needs editing first: Enter copies
            row["copy"] = c["cmd"]
            row["subtitle"] += "  ·  Enter copies"
        else:
            if c.get("out"):
                row["subtitle"] += "  ·  output in a terminal"
            row["actions"] = [{"id": "copy", "title": "Copy command", "key": "ctrl+y"}]
        rows.append(row)
    return rows


def command_action(action, item):
    c = load_commands()[int(item)]
    if action == "copy":
        send({"type": "effect", "do": "copy", "text": c["cmd"]})
    elif c.get("out"):
        in_terminal(c["cmd"])
    else:
        spawn(["bash", "-c", c["cmd"]])
    return None


# --- prompts (PROMPT_FILES in bin/omarchy-show-prompts, one prompt per H2) ---


def prompt_files():
    env = os.environ.get("OMARCHY_PROMPT_FILES")
    if env:
        return [Path(p) for p in env.split(":") if p]
    text = binpath("omarchy-show-prompts").read_text()
    block = re.search(r"PROMPT_FILES=\((.*?)\)", text, re.DOTALL)
    files = []
    for line in (block[1] if block else "").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            files.append(Path(os.path.expandvars(shlex.split(line)[0])))
    return files


def load_prompts():
    prompts = {}
    for path in prompt_files():
        if not path.is_file():
            continue
        title, body = None, []
        for line in path.read_text().splitlines() + ["## "]:
            m = re.match(r"^##\s+(.*)", line)
            if m:
                if title and title not in prompts:
                    prompts[title] = "\n".join(body).strip("\n")
                title, body = m[1], []
            elif title is not None:
                body.append(line)
    return list(prompts.items())


def prompt_rows(_text):
    rows = []
    for i, (title, body) in enumerate(load_prompts()):
        first = next((l for l in body.splitlines() if l.strip()), "")
        rows.append({"id": str(i), "title": title, "subtitle": first[:120],
                     "copy": body, "preview": True})
    return rows


def prompt_preview(item):
    title, body = load_prompts()[int(item)]
    return {"format": "md", "text": f"## {title}\n\n{body}"}


# --- GitHub repos (~/.config/eee/counts, sub views of bin/omarchy-show-repos) ---


def load_subviews():
    text = binpath("omarchy-show-repos").read_text()
    m = re.search(r"SUBVIEWS=\$\(\s*cat <<'EOF'\n(.*?)\nEOF", text, re.DOTALL)
    views = []
    for line in (m[1] if m else "").splitlines():
        label, _, path = line.partition("\t")
        views.append((label.strip(), path.strip()))
    return views or [("Code (Overview)", "")]


def load_repos():
    path = Path(os.environ.get("EEE_COUNTS_FILE") or HOME / ".config/eee/counts")
    repos = []
    for line in path.read_text().splitlines() if path.is_file() else []:
        parts = line.split()
        if len(parts) >= 2 and parts[-1].isdigit() and "/" in parts[0]:
            repos.append((parts[0], int(parts[-1])))
    return sorted(repos, key=lambda r: (-r[1], r[0]))


def repo_rows(_text):
    return [{"id": repo, "title": repo, "subtitle": f"opened {n}×  ·  Tab: sub views",
             "url": f"https://github.com/{repo}", "children": True}
            for repo, n in load_repos()]


def repo_children(item):
    return [{"id": f"repos:{item}{path}", "title": label, "subtitle": item,
             "url": f"https://github.com/{item}{path}"} for label, path in load_subviews()]


# --- reminders (bin/omarchy-remind add/list/cancel) ---


def remind(*args):
    return subprocess.run([str(binpath("omarchy-remind")), *args],
                          capture_output=True, text=True, timeout=10)


def remind_rows(text):
    rows = []
    if text.strip():
        rows.append({"id": "new:" + text.strip(), "title": f"Remind me: {text.strip()}",
                     "subtitle": "Enter schedules it (25m tea, 1h30m call, 14:30 standup)",
                     "score": 1000})
    listed = remind("list")
    for line in listed.stdout.splitlines():
        rid, _, display = line.partition("\t")
        if rid and (not text.strip() or words_match(text, display)):
            rows.append({"id": rid, "title": display, "subtitle": "Enter cancels",
                         "confirm": "Cancel this reminder?", "score": 10,
                         "badge": {"text": "pending", "tone": "info"}})
    return rows


def remind_action(_action, item):
    if item.startswith("new:"):
        out = remind("add", *item[4:].split(" ", 1))
        if out.returncode:
            raise RuntimeError(out.stderr.strip() or "could not schedule")
        return out.stdout.strip().partition("\t")[2] or "reminder set"
    remind("cancel", item)
    return "reminder cancelled"


# --- themes (~/.config/omarchy/themes, bin/omarchy-theme-next [name]) ---


def theme_rows(_text):
    themes = HOME / ".config/omarchy/themes"
    current = HOME / ".config/omarchy/current/theme"
    active = os.path.basename(os.readlink(current)) if current.is_symlink() else ""
    rows = [{"id": "", "title": "Next theme", "subtitle": "cycle to the next theme",
             "score": 1000}]
    names = sorted(p.name for p in themes.iterdir()) if themes.is_dir() else []
    for i, name in enumerate(names):
        row = {"id": name, "title": name, "subtitle": "Enter switches", "score": 500 - i}
        if name == active:
            row["badge"] = {"text": "current", "tone": "ok"}
        rows.append(row)
    return rows


def theme_action(_action, item):
    spawn([binpath("omarchy-theme-next"), *([item] if item else [])])


# --- Claude Desktop profiles (bin/omarchy-claude-desktop) ---


def claude_desktop():
    return cached("cd", 3600, lambda: runpy.run_path(str(binpath("omarchy-claude-desktop"))))


def claude_rows(_text):
    ns = claude_desktop()
    profiles = HOME / ".claude-instances"
    workspace = json.loads(ns["hypr"]("-j", "activeworkspace"))["id"]
    running = ns["running_profiles"](profiles)
    clients = json.loads(ns["hypr"]("-j", "clients"))
    rows = []
    for i, (label, slug) in enumerate(ns["menu_entries"](workspace, running, clients).items()):
        name, _, rest = label.partition(" — ")
        rows.append({"id": slug, "title": name, "subtitle": rest, "score": 100 - i})
    return rows


def claude_action(_action, item):
    ns = claude_desktop()
    workspace = json.loads(ns["hypr"]("-j", "activeworkspace"))["id"]
    ns["activate"](item, HOME / ".claude-instances", workspace)


# --- omarchy actions (one-shot scripts in bin/) ---

ACTIONS = [
    ("theme-next", "Next theme", "omarchy-theme-next", False),
    ("background-next", "Next background", "swaybg-next", False),
    ("airpods", "Toggle AirPods connection", "omarchy-airpods-toggle", False),
    ("dictation", "Toggle dictation (whisper)", "transcribe.sh", False),
    ("keybindings-window", "Keybindings window", "omarchy-show-keybindings", False),
    ("sync-apps", "Sync web apps and icons", "omarchy-sync-applications", False),
    ("update", "Update Omarchy", "omarchy-update", True),
]


def action_rows(text, main=False):
    if main and not text.strip():
        return []
    rows = [{"id": aid, "title": title, "subtitle": f"omarchy: {script}"}
            for aid, title, script, _ in ACTIONS]
    return [r for r in rows if words_match(text, r["title"], r["subtitle"])] if main else rows


def action_action(_action, item):
    for aid, _title, script, terminal in ACTIONS:
        if aid == item:
            if terminal:
                in_terminal(shlex.quote(str(binpath(script))))
            else:
                spawn([binpath(script)])
            return None
    raise RuntimeError(f"unknown action {item}")


MODES = {
    "keys": (keybinding_rows, None),
    "commands": (command_rows, command_action),
    "prompts": (prompt_rows, None),
    "repos": (repo_rows, None),
    "remind": (remind_rows, remind_action),
    "themes": (theme_rows, theme_action),
    "claude": (claude_rows, claude_action),
    "actions": (action_rows, action_action),
}
PREVIEWS = {"keys": keybinding_preview, "prompts": prompt_preview}
EMPTY = {
    "keys": "No keybindings found",
    "commands": "No commands in omarchy-show-commands",
    "prompts": "No prompts: check PROMPT_FILES in omarchy-show-prompts",
    "repos": "No repos in ~/.config/eee/counts",
    "remind": "No reminders: type a time and a message, e.g. 25m tea",
    "themes": "No themes in ~/.config/omarchy/themes",
}
ERRORS = (OSError, ValueError, KeyError, IndexError, RuntimeError, subprocess.SubprocessError)


def handle(msg):
    kind, mid = msg.get("type"), msg.get("id")
    if kind == "hello":
        CAPS.update(msg.get("caps") or [])
        send({"type": "ready", "v": 1})
        return
    if mid is None:  # event, effect_result, cancel, ...
        return
    try:
        if kind == "query":
            mode, text = msg.get("mode"), msg.get("text", "")
            if mode not in MODES:
                send({"type": "done", "id": mid})
                return
            rows = (action_rows(text, msg.get("main", False)) if mode == "actions"
                    else MODES[mode][0](text))
            for row in rows:  # actions carry no mode: namespace every row id
                row["id"] = f"{mode}:{row['id']}"
            send({"type": "items", "id": mid, "items": rows[:500], "more": False,
                  "empty_text": EMPTY.get(mode, "Nothing here")})
        elif kind == "children":
            mode, _, item = msg.get("item", "").partition(":")
            rows = repo_children(item) if mode == "repos" else []
            send({"type": "items", "id": mid, "items": rows, "more": False})
        elif kind == "preview":
            mode, _, item = msg.get("item", "").partition(":")
            fn = PREVIEWS.get(mode)
            if not fn:
                send({"type": "done", "id": mid})
                return
            send({"type": "preview", "id": mid, "item": msg["item"], **fn(item)})
        elif kind == "action":
            mode, _, item = (msg.get("item") or "").partition(":")
            fn = MODES.get(mode, (None, None))[1]
            toast = fn(msg.get("action", "default"), item) if fn else None
            send({"type": "done", "id": mid, **({"toast": toast} if toast else {})})
        else:
            send({"type": "done", "id": mid})
    except ERRORS as error:
        log(f"{kind} failed: {error!r}")
        text = str(error) or type(error).__name__
        if isinstance(error, OSError) and error.filename:
            text = f"{Path(str(error.filename)).name}: {error.strerror}"
        send({"type": "error", "id": mid, "message": text})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            log(f"bad line: {line[:200]}")
            continue
        if msg.get("type") == "shutdown":
            break
        handle(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
