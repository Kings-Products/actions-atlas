"""Runs a script inside an installed Chrome (headless) and returns what it reported.

Standard library only. A page of a built site is copied with a test script appended; Chrome loads
it from disk, runs the site's own script, then the test script, and dumps the DOM, where the test
script left its result as JSON in `<pre id="smoke-result">`.
"""

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 60
_MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
_RESULT = re.compile(r'<pre id="smoke-result">(.*?)</pre>', re.DOTALL)
_SITE_SCRIPT = re.compile(r'<script src="[^"]*site\.js"></script>')

PREAMBLE = """
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const out = {};
const publish = () => {
  const pre = document.createElement('pre');
  pre.id = 'smoke-result';
  pre.textContent = JSON.stringify(out);
  document.body.appendChild(pre);
};
"""


def find_chrome() -> str | None:
    """The Chrome or Chromium to use: `CHROME`, a known command, or the macOS application."""
    wanted = os.environ.get("CHROME")
    if wanted:
        return wanted
    for command in _COMMANDS:
        found = shutil.which(command)
        if found:
            return found
    return _MAC_CHROME if Path(_MAC_CHROME).is_file() else None


def run_page(
    chrome: str,
    page: Path,
    script: str,
    before_site_script: str = "",
    width: int = 1400,
    height: int = 800,
) -> dict:
    """Load a page with `script` appended and return the object the script reported.

    Args:
        chrome: Path of the Chrome executable.
        page: A built page of a site; it is copied next to itself, the original is untouched.
        script: Body of an async function that fills `out`; `wait(ms)` is available.
        before_site_script: Code that runs before the site's own script.
        width: Window width in pixels.
        height: Window height in pixels.

    Returns:
        The reported object; an `error` key when the script threw.

    Raises:
        RuntimeError: Chrome failed, timed out, or the script never reported.
    """
    source = page.read_text(encoding="utf-8")
    if before_site_script:
        source = _SITE_SCRIPT.sub(
            lambda m: f"<script>{before_site_script}</script>{m.group(0)}", source
        )
    test = (
        f"<script>(async () => {{ {PREAMBLE} try {{ {script} }} catch (e) {{ out.error = String(e); }}"
        " publish(); })();</script>"
    )
    copy = page.with_name(f"smoke-{page.name}")
    copy.write_text(source.replace("</body>", f"{test}</body>"), encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="atlas-chrome-") as profile:
        command = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--disable-extensions",
            "--disable-background-networking",
            "--allow-file-access-from-files",
            f"--user-data-dir={profile}",
            f"--window-size={width},{height}",
            "--virtual-time-budget=8000",
            "--dump-dom",
            copy.as_uri(),
        ]
        if os.environ.get("CI"):
            command.insert(1, "--no-sandbox")
        try:
            done = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=TIMEOUT_SECONDS,
                check=False,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"Chrome did not finish in {TIMEOUT_SECONDS} seconds") from error
    found = _RESULT.search(done.stdout)
    if done.returncode != 0 or not found:
        raise RuntimeError(f"Chrome gave no result (exit {done.returncode}): {done.stderr[-400:]}")
    return json.loads(html.unescape(found.group(1)))
