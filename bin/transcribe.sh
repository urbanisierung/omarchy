#!/bin/bash
# Toggle local whisper.cpp dictation: thin wrapper around `magic transcribe`
# (recording, transcription, copy and typing live in magic; see `magic transcribe --help`,
# config ~/.config/magic/transcribe.toml, checks in `magic doctor`).
for m in "$HOME/.local/bin/magic" "$(command -v magic 2>/dev/null)"; do
    [[ -n $m && -x $m ]] && exec "$m" transcribe toggle "$@"
done
notify-send -u critical "Whisper Error" "magic not found: install magic (magic.boringdevtools.com)"
exit 1
