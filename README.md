# Omarchy

Turn a fresh Fedora installation into a fully-configured, beautiful, and modern web development system based on Hyprland by running a single command. That's the one-line pitch for Omarchy (adapted from the original Arch version for Omakub). No need to write bespoke configs for every essential tool just to get started or to be up on all the latest command-line tools. Omarchy is an opinionated take on what Linux can be at its best.

**Note**: This version has been adapted for Fedora Linux. The original was designed for Arch Linux.

Read more at [omarchy.org](https://omarchy.org).

## Installation status

Fresh-install repairs are in progress; do not run the installer on your daily-use
workstation to test them. See the [audit and action plan](docs/README.md).
The previously advertised `https://u11g.com/install` endpoint did not return a
usable installer during the audit and has not been repaired or revalidated.

Bootstrap now refuses to replace any existing `~/.local/share/omarchy` path,
including symlinks. A fresh clone is validated in temporary storage before being
published. If installation fails after publication, the checkout is retained for
inspection; rerunning bootstrap will refuse it rather than delete it. Do not
remove your working checkout to bypass this protection. Installation stages are
not yet fully safe to rerun: review the failure and back up affected configuration
before invoking the retained `install.sh` with Bash in a disposable test system.

`OMARCHY_REF` can select a branch, tag, or other fetchable Git ref. Named branches
retain tracking; tags and fetch-only refs produce detached checkouts that the
existing update helper cannot update normally. No ref selection skips validation.

Installer regression tests use temporary homes and fake package/privilege/session
commands; Git integration uses only local repositories. Run all tests with
`python3 -B -m unittest discover -s tests`. These tests do not perform a real
Fedora installation or establish first-login readiness.

For disposable laptop testing, see the [guided Kickstart USB guide](docs/kickstart-usb.md).
It includes ISO preparation/build tooling and a pinned first-login setup offer.
Real ISO boot and fresh-install validation remain outstanding; it is not an
unattended disk-wiping installer.

TODOs: Install eza, yazi

Graphics Intel: https://fostips.com/hardware-acceleration-video-fedora/?amp=1
Start Zoom:

```
[Desktop Entry]
Name=Zoom Workplace
Comment=Zoom Video Conference
Exec=env QT_QPA_PLATFORM=xcb /usr/bin/zoom %U
Icon=Zoom
Terminal=false
Type=Application
Encoding=UTF-8
Categories=Network;Application;
StartupWMClass=zoom
MimeType=x-scheme-handler/zoommtg;x-scheme-handler/zoomus;x-scheme-handler/tel;x-scheme-handler/callto;x-scheme-handler/zoomphonecall;x-scheme-handler/zoomphonesms;x-sche>
X-KDE-Protocols=zoommtg;zoomus;tel;callto;zoomphonecall;zoomphonesms;zoomcontactcentercall;
Name[en_US]=Zoom Workplace
```

## Lock screen status

All themes include the weekday, full date, and year progress above the clock,
a clock above the password field, elapsed lock time below it,
and battery plus system status at the bottom. The calendar uses local time and
refreshes every minute; year progress accounts for leap years. Dark translucent backplates keep
the text readable on light backgrounds. The labels are configured in
`config/hypr/hyprlock-status.conf`; changes appear the next time you lock.

`bin/omarchy-lock-status` uses Python 3's standard library and local Linux system
data only. Lock duration is measured from hyprlock startup, includes suspend time,
and refreshes every 10 seconds. Battery status excludes peripherals and is hidden
when no system battery is available. System status shows one-minute CPU load
(not CPU percentage) and RAM usage based on available memory, also every 10 seconds.
Authentication, display-off behavior, and power profiles are unchanged.

Tests: `python3 -m unittest discover -s tests`.

## Terminal and repository tools

These command-line helpers are available from the terminal:

- **`bt`** shares a terminal in a browser using `ttyd` and `tmux`.
  - `bt --share [name]` starts a read-only browser view; type in your terminal.
  - `bt --present [name]` lets you type from either the browser or terminal.
  - The command prints the browser URL. Session names default to `presentation`.
    Use `bt --list` to see active sessions, `bt --kill NAME` to stop one, or
    `bt --kill` to stop all sessions. Closing the browser does not stop a session.
- **`ee`** opens a terminal interface for environment files in
  `~/.config/envvars`. Navigate and preview files, press **Enter** to source a
  file, **Ctrl+E** to edit it, **Ctrl+R** for a report, and **Esc** to quit.
- **`eee`** opens the repository usage report. Use it to browse repository
  history and usage; **Esc** goes back or exits.

Run `bt --help` for its options. `bt` requires `ttyd`, `tmux`, and `lsof`.

## Keyboard shortcuts

**Super+K** opens a searchable native shortcut library with categories, readable
action names, keycaps, shortcut modes, and expandable source/action details.
The catalog follows the main Hyprland configuration's includes rather than
maintaining a second list. JSON export is available in the window and through
`omarchy-show-keybindings --export ~/keybindings.json`.

See [the shortcut catalog guide](docs/keybindings.md) for discovery rules,
custom descriptions, JSON fields, and headless usage.

## Web apps

Super+A (ChatGPT), Super+Shift+A (Grok), Super+Y (YouTube), Super+Shift+G (WhatsApp) and Super+Alt+G (Google
Messages) run `magic app open <name>`: it goes to the app's window, or starts the app. The list is
`config/magic/apps.toml`; `bin/omarchy-config-link` links it to `~/.config/magic/`. After a change run
`magic app sync`, and Chrome installs the apps. This needs a magic release with `magic app`.

## Screen sharing

Chrome window/screen sharing needs the user session target and the portals.
`omarchy-session-start` (first Hyprland autostart) starts `hyprland-session.target`
or the `omarchy-session.target` shim; `omarchy-hyprland` (login wrapper) clears stale
targets. `omarchy-restart-portals` restarts the portals; `omarchy-screenshare-diag`
writes a read-only report to `~/screenshare-diag-<time>.txt`.

## Magic palette plugin

This repository is a [magic](https://github.com/boringdevtools/magic) palette
marketplace. Install the `omarchy` plugin with one command:

```sh
magic palette plugin add urbanisierung/omarchy
```

The plugin reads data from the omarchy checkout (`$OMARCHY_PATH`, default
`~/.local/share/omarchy`). Type `>` and a prefix in the palette:

| Prefix | Mode | Source | Enter |
| --- | --- | --- | --- |
| `kb` | Keybindings | `omarchy-show-keybindings --json` | copy the keys |
| `cm` | Useful commands | `omarchy-show-commands` | run (Ctrl+Y copies) |
| `pm` | Prompts | `omarchy-show-prompts` files | copy the prompt |
| `gb` | GitHub repos | `~/.config/eee/counts` | open on github.com; Tab shows sub views |
| `rm` | Reminders | `omarchy-remind add/list/cancel` | `25m tea` schedules; a pending one cancels |
| `th` | Themes | `~/.config/omarchy/themes` | switch (`omarchy-theme-next <name>`) |
| `cp` | Claude Desktop profiles | `omarchy-claude-desktop` | focus or start the profile |
| `om` | Omarchy actions (also in root search) | `bin/` scripts | run it |

Magic already has built-in modes for Claude usage (`u`), Claude Code sessions
(`c`), power profiles (`z`), eee repos (`eee`), env files (`ee`), GitHub PRs
(`pr`), translation (`t`), and apps, files, and bookmarks. The plugin does not
duplicate them.

After a change in `palette/`, run `tools/palette_index.py` to update
`palette-index.toml`.

## License

Omarchy is released under the [MIT License](https://opensource.org/licenses/MIT).
