"""Exercise the renewal hook with disposable command doubles, never real Docker."""
from __future__ import annotations

import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def shell_path(path: Path) -> str:
    value = path.resolve().as_posix()
    return "/" + value[0].lower() + value[2:] if os.name == "nt" else value


@unittest.skipUnless(shutil.which("bash"), "Bash is required for shell hook checks.")
class ServerTlsHookTests(unittest.TestCase):
    def run_hook(self, *, matches: bool = True, nginx_fails: bool = False):
        with tempfile.TemporaryDirectory(prefix="entropy-hook-") as directory:
            root = Path(directory)
            (root / ".env.server").write_text("# synthetic only\n", encoding="utf-8")
            (root / "tls").mkdir()
            binaries = root / "bin"
            binaries.mkdir()
            trace = root / "trace"
            for name, script in {
                "install": '#!/bin/sh\nprintf "install %s\\n" "$*" >> "$TRACE"\n',
                "docker": (
                    '#!/bin/sh\nprintf "docker %s\\n" "$*" >> "$TRACE"\n'
                    'data=$(cat)\n[ -z "$data" ] || exit 91\n'
                    'case "$*" in *"nginx -t") exit "${NGINX_TEST_FAIL:-0}" ;; esac\n'
                ),
            }.items():
                target = binaries / name
                target.write_text(script, encoding="utf-8", newline="\n")
                target.chmod(0o700)
            env = dict(os.environ, TRACE=shell_path(trace), NGINX_TEST_FAIL="1" if nginx_fails else "0",
                       RENEWED_LINEAGE="/etc/letsencrypt/live/" + ("entropy.test" if matches else "other.test"))
            # Export the POSIX PATH inside Bash; Windows PATH uses semicolons.
            arguments = [shell_path(ROOT / "scripts/renew_server_tls.sh"), shell_path(root),
                         shell_path(root / "tls"), "entropy.test"]
            script = 'export PATH=' + shlex.quote(shell_path(binaries)) + ':"$PATH"\n'
            script += '/bin/sh ' + shlex.join(arguments) + '\nstatus=$?\n'
            script += 'printf "remaining-script-ran\\n"\nexit "$status"\n'
            result = subprocess.run([shutil.which("bash"), "-s"], input=script, env=env,
                                    text=True, capture_output=True, timeout=15, check=False)
            return result, trace.read_text(encoding="utf-8") if trace.exists() else ""

    def test_other_lineage_is_ignored_without_copying_or_reloading(self):
        result, trace = self.run_hook(matches=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(trace, "")

    def test_matching_renewal_checks_then_reloads_without_swallowing_script_stdin(self):
        result, trace = self.run_hook()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("remaining-script-ran", result.stdout)
        self.assertEqual(trace.count("install -m 0640 -o root -g 101"), 2)
        self.assertLess(trace.index("nginx -t"), trace.index("nginx -s reload"))
        self.assertNotIn(" up ", trace)

    def test_invalid_nginx_configuration_stops_before_reload(self):
        result, trace = self.run_hook(nginx_fails=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("remaining-script-ran", result.stdout)
        self.assertNotIn("nginx -s reload", trace)


if __name__ == "__main__":
    unittest.main()
