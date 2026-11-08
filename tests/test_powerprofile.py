import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin/omarchy-powerprofile"


class PowerProfileLockTests(unittest.TestCase):
    def test_lock_uses_balanced_and_unlock_restores_previous_profile(self):
        for initial in ("power-saver", "balanced", "performance"):
            with self.subTest(initial=initial), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                profile = root / "profile"
                profile.write_text(initial)
                busctl = root / "busctl"
                busctl.write_text(
                    '#!/bin/bash\n'
                    'if [[ "$2" == "get-property" ]]; then\n'
                    '  printf \'s "%s"\\n\' "$(cat "$PROFILE_FILE")"\n'
                    'else\n'
                    '  printf "%s\\n" "${!#}" > "$PROFILE_FILE"\n'
                    '  printf "%s\\n" "${!#}" >> "$PROFILE_LOG"\n'
                    'fi\n'
                )
                busctl.chmod(0o755)
                log = root / "set-log"
                env = {
                    **os.environ,
                    "PATH": f"{root}:{os.environ['PATH']}",
                    "XDG_RUNTIME_DIR": str(root),
                    "PROFILE_FILE": str(profile),
                    "PROFILE_LOG": str(log),
                }

                def run(command):
                    subprocess.run([str(SCRIPT), command], env=env, check=True)

                run("lock")
                self.assertEqual(profile.read_text().strip(), "balanced")
                run("lock")
                run("unlock")
                self.assertEqual(profile.read_text().strip(), initial)
                self.assertFalse((root / "omarchy-powerprofile.prelock").exists())
                expected = [] if initial == "balanced" else ["balanced", initial]
                self.assertEqual(
                    log.read_text().splitlines() if log.exists() else [], expected
                )


if __name__ == "__main__":
    unittest.main()