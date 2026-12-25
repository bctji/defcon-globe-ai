"""Tries the package on every Python that it promises to run on, and prints the tables of RESULTS.md.

    python3 dev/pythons/run.py                                          3.10 to 3.15, the newest release of each: bare and full, the tests in three orders
    python3 dev/pythons/run.py --only 3.10-full,3.15-bare --orders 1    some of it
    python3 dev/pythons/run.py --versions 3.10.0,3.12.0 --orders 1      other releases
    python3 dev/pythons/run.py --wine --orders 1                        the Pythons for Windows, through Wine (apt-get install wine wine64)

"bare" has nothing but the package and pytest, "full" has all extras. In each environment: every module is imported with warnings as errors, the commands say
what they can do, and the tests that need no game run (`tests/unit`, `tests/recorded`). The Pythons come from uv, which comes from PyPI. Everything goes into
the folder runs/pythons of this repository, which git does not see, and stays there: the second time is quicker, and `--new` makes the environments again.

Nothing here is for the user of the package. It needs Linux, any Python from 3.10 on, and half an hour on four processors.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ElementTree
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
AI = ROOT / "ai"
VERSIONS = "3.10,3.11,3.12,3.13,3.14,3.15"
EXTRAS = {"bare": "", "full": "[all]"}
NEEDS_AN_EXTRA = ("defcon_ai.player.claude",)               # Only imported by who asks for Claude, and he is told what to install
COMMANDS = {"defcon --help": ["defcon_ai", "--help"], "defcon orders --words": ["defcon_ai", "orders", "--words"], "defcon doctor --no-start": ["defcon_ai", "doctor", "--no-start"],
            "defcon-player --help": ["defcon_ai.player.main", "--help"], "defcon-table --help": ["defcon_ai.player.table", "--help"], "defcon-arena --help": ["defcon_ai.arena", "--help"],
            "defcon-album --help": ["defcon_ai.album", "--help"], "defcon-mcp --help": ["defcon_ai.mcp_server", "--help"]}

# Several runs of the tests at once would meet at the same ports. So each has a network of its own, with nothing in it but this computer, where that is allowed
OWN_NETWORK = """
import fcntl, os, socket, struct, sys
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as link:
    fcntl.ioctl(link, 0x8914, struct.pack("16sh", b"lo", 0x41))         # SIOCSIFFLAGS: up and running
os.execvp(sys.argv[1], sys.argv[1:])
"""

# For the Pythons of Windows: what Windows has and Wine 9.0 has not. Without the names, the libraries take their other way
WINE_GAPS = '''
import _winapi, os, site, socket, sys
if hasattr(_winapi, "CopyFile2"):                       # shutil.copy2, from Python 3.12 on
    del _winapi.CopyFile2
for name in ("TCP_KEEPIDLE", "TCP_KEEPINTVL", "TCP_KEEPCNT"):       # The connections of Anthropic's SDK
    if hasattr(socket, name):
        delattr(socket, name)
class Listing:                                          # Asked what is in a file, Windows says 267 (no folder), and Wine 123 (an invalid name)
    def __init__(self, real):
        self.real = real
    def __call__(self, path=None):
        try:
            return self.real(path)
        except OSError as error:
            if error.winerror == 123 and os.path.isfile(path):
                raise OSError(0, "The directory name is invalid", path, 267) from None
            raise
os.listdir, os.scandir = Listing(os.listdir), Listing(os.scandir)
if sys.version_info >= (3, 15):                         # `calendar` asks for %OB. The strftime of Windows takes no notice of the O, the one of Wine refuses it
    import importlib.util
    spec = importlib.util.find_spec("calendar")
    with open(spec.origin, encoding="utf-8") as file:
        source = file.read().replace("'%OB'", "'%B'").replace("'%Ob'", "'%b'")
    sys.modules["calendar"] = module = importlib.util.module_from_spec(spec)
    exec(compile(source, spec.origin, "exec"), module.__dict__)
site.addsitedir(os.path.dirname(os.path.abspath(__file__)))         # For pywin32.pth
'''


@dataclass
class Environment:
    """A Python with the package in it."""

    version: str
    kind: str
    home: Path
    command: list[str] = field(default_factory=list)
    variables: dict[str, str] | None = None         # None: those that we have ourselves
    release: str = ""
    remarks: list[str] = field(default_factory=list)            # Good to know
    troubles: list[str] = field(default_factory=list)
    runs: list[dict[str, Any]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return f"{self.version}-{self.kind}"

    @property
    def pytest(self) -> str:
        return "pytest>=8,<9.2" if self.version == "3.10.0" else "pytest>=8"       # 9.2 cannot run even an empty test on this one

    def run(self, *words: str, inside: Sequence[str] = (), **more: str) -> subprocess.CompletedProcess[bytes]:
        """Runs this Python in the folder ai. Through pipes, because Windows programs under Wine take neither files nor /dev/null. It has half an hour."""
        process = subprocess.Popen([*inside, *self.command, *words], cwd=AI, env={**(os.environ if self.variables is None else self.variables), **more}, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        began, over = time.monotonic(), 0
        while True:
            try:
                out, err = process.communicate(b"", timeout=5)
                return subprocess.CompletedProcess(process.args, process.returncode, out, err)
            except subprocess.TimeoutExpired:
                if time.monotonic() - began > 1800:
                    process.kill()
                if self.variables:
                    ours = self.in_our_wine()
                    over = over + 1 if process.poll() is not None or not any(b"wineserver" in line for line in ours.values()) else 0
                    if over == 3:                           # It has ended and left something behind, or the server of Wine has died. What is left holds our pipes, and would do so for ever
                        for number in ours:
                            os.kill(number, signal.SIGKILL)

    def in_our_wine(self) -> dict[int, bytes]:
        """The processes of this environment's own Wine, with their command lines."""
        assert self.variables is not None
        ours, found = f"WINEPREFIX={self.variables['WINEPREFIX']}".encode(), {}
        for place in Path("/proc").glob("[0-9]*"):
            try:
                if ours in (place / "environ").read_bytes().split(b"\0"):
                    found[int(place.name)] = (place / "cmdline").read_bytes()
            except OSError:                                 # It is not ours to read, or has just ended
                pass
        return found


def shell(*words: str | Path, **more: str) -> str:
    done = subprocess.run([str(word) for word in words], env={**os.environ, **more}, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, words))}\n{done.stdout}{done.stderr}")
    return done.stdout


def own_network() -> list[str]:
    """What has to stand before a command so that it runs in a network of its own. Only root may ask for one."""
    words = ["unshare", "-n", sys.executable, "-I", "-c", OWN_NETWORK]
    if shutil.which("unshare") and not subprocess.run([*words, "true"], capture_output=True).returncode:
        return words
    print("The runs share the network of this computer, so two of them may now and then want the same port. As root they would not.")
    return []


def fetch_uv(home: Path) -> Path:
    """The newest uv, because an older one does not know the newest Pythons."""
    if not (home / "uv").exists():
        shell(sys.executable, "-m", "venv", home / "uv")
        shell(home / "uv" / "bin" / "python", "-m", "pip", "install", "-q", "--upgrade", "uv")
    return home / "uv" / "bin" / "uv"


def fetch_python(uv: Path, home: Path, version: str, wine: bool) -> Path:
    """The program of the newest release of a version, or of exactly the release that was named."""
    shell(uv, "python", "install", "--no-bin", f"cpython-{version}-windows-x86_64-none" if wine else version, UV_PYTHON_INSTALL_DIR=str(home / "builds"))
    pattern = re.compile(rf"cpython-({re.escape(version)}(?:\.\d+)*)-{'windows' if wine else 'linux'}-.*")
    found = {tuple(map(int, match[1].split("."))): folder for folder in (home / "builds").iterdir() if (match := pattern.fullmatch(folder.name)) and match[1].count(".") == 2}
    return found[max(found)] / ("python.exe" if wine else "bin/python3")


def prepare(environment: Environment, uv: Path, python: Path, wine: bool, new: bool) -> None:
    """Installs the package. On Linux as its README says, with the pip that came with this Python. For Windows, uv puts the libraries into a folder."""
    place = environment.home / ("wine" if wine else "environments") / environment.name
    if new:
        shutil.rmtree(place, ignore_errors=True)
    if not wine:
        environment.command = [str(place / "bin" / "python")]
        if not place.exists():
            shell(python, "-m", "venv", place)
            if environment.run("-c", "import sys, pip; sys.exit(int(pip.__version__.split('.')[0]) < 22)").returncode:
                environment.remarks.append("its own pip is too old for `pip install -e`, so it was renewed")
                shell(place / "bin" / "python", "-m", "pip", "install", "-q", "--disable-pip-version-check", "--upgrade", "pip")
            shell(place / "bin" / "python", "-m", "pip", "install", "-q", "--disable-pip-version-check", "-e", f"{AI}{EXTRAS[environment.kind]}", environment.pytest)
    else:
        wanted = re.findall(r'^all = \[(.*)\]$', (AI / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)[0] if environment.kind == "full" else ""
        if not place.exists():
            shell(uv, "pip", "install", "-q", "--python-platform", "x86_64-pc-windows-msvc", "--python-version", environment.version, "--only-binary", ":all:", "--target", place / "lib",
                  environment.pytest, *re.findall(r'"([^"]+)"', wanted))
        (place / "lib" / "sitecustomize.py").write_text(WINE_GAPS, encoding="utf-8")
        environment.command = ["wine", str(python)]
        environment.variables = {"PATH": "/usr/bin:/bin", "HOME": str(place), "LC_ALL": "C.UTF-8", "WINEARCH": "win64", "WINEPREFIX": str(place / "prefix"), "WINEDEBUG": "-all",
                                 "WINEDLLOVERRIDES": "mscoree,mshtml=", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": f"Z:{place / 'lib'};Z:{AI / 'src'}"}
        subprocess.run(["wineboot", "-i"], env=environment.variables, stdin=subprocess.DEVNULL, capture_output=True)
        (place / "prefix" / "drive_c" / "t").mkdir(exist_ok=True)
    environment.release = environment.run("-c", "import platform; print(platform.python_version())").stdout.decode().strip()


def look(environment: Environment) -> None:
    """Every module with warnings as errors, compiled anew so that the compiler can complain too, and what each command says."""
    modules = sorted(".".join(path.relative_to(AI / "src").with_suffix("").parts).removesuffix(".__init__") for path in (AI / "src").rglob("*.py") if path.name != "__main__.py")
    fresh = environment.home / "fresh" / environment.name
    if environment.kind == "bare":
        modules = [module for module in modules if module not in NEEDS_AN_EXTRA]
    for some in (", ".join(modules), *modules):             # All at once. If that fails, one by one
        done = environment.run("-W", "error", "-c", f"import {some}", PYTHONPYCACHEPREFIX=f"Z:{fresh}" if environment.variables else str(fresh))
        if done.returncode and some in modules:
            environment.troubles.append(f"import {some}: {done.stderr.decode('utf-8', 'replace').strip().splitlines()[-1]}")
        if not done.returncode and some not in modules:
            break
    for name, words in COMMANDS.items():
        done = environment.run("-W", "error", "-m", *words)
        if done.returncode not in ((0, 1) if "doctor" in name else (0,)) or b"Traceback" in done.stderr or not done.stdout.strip():         # The doctor says 1 where there is no game
            environment.troubles.append(f"{name}: exit code {done.returncode} {done.stderr.decode('utf-8', 'replace')[-300:]}")
    shutil.rmtree(fresh, ignore_errors=True)


def order_of(number: int) -> list[str]:
    """The test files as pytest finds them (1), from the last to the first (2), or shuffled (3 and more)."""
    files = [str(path.relative_to(AI)) for folder in ("unit", "recorded") for path in sorted((AI / "tests" / folder).glob("test_*.py"))]
    if number == 1:
        return ["tests/unit", "tests/recorded"]
    if number == 2:
        return files[::-1]
    return random.Random(number).sample(files, len(files))


def test(environment: Environment, number: int, inside: Sequence[str]) -> None:
    out = environment.home / "said" / ("wine" if environment.variables else "linux")
    out.mkdir(parents=True, exist_ok=True)
    log, notes = out / f"{environment.name}.{number}.log", out / f"{environment.name}.{number}.xml"
    windows = [f"--basetemp=C:/t/{number}", f"--junitxml=Z:{notes}"] if environment.variables else [f"--junitxml={notes}"]
    house = f"C:/t/house-{number}" if environment.variables else str(environment.home / "houses" / f"{environment.name}.{number}")      # Several runs at once must not meet in one
    notes.unlink(missing_ok=True)
    found: dict[str, Any] = {"order": number, "passed": 0, "failed": 0, "skipped": 0, "xfailed": 0, "seconds": 0.0, "names": []}
    environment.runs.append(found)
    try:
        for again in (True, False):
            if environment.variables:                       # The server of Wine makes the connections for everybody, so a new one has to start inside. The old one ends by itself in seconds
                subprocess.run(["wineserver", "-w"], env=environment.variables, stdin=subprocess.DEVNULL, capture_output=True)
            done = environment.run("-m", "pytest", *order_of(number), "-q", "-rsfExX", "-p", "no:cacheprovider", *windows, inside=inside, DEFCON_AI_HOME=house)
            log.write_bytes(done.stdout + done.stderr)
            if notes.exists() or not environment.variables or not again:
                break
            environment.remarks.append(f"in order {number} pytest did not come to its end, because the server of Wine died, as it does now and then. So this is the second try")
        suite = next(ElementTree.parse(notes).getroot().iter("testsuite"))
    except (OSError, ElementTree.ParseError):
        found["failed"], found["names"] = 1, [f"pytest did not come to its end, see {log}"]
        return
    for case in suite.iter("testcase"):
        skipped, broken = case.find("skipped"), case.find("failure") is not None or case.find("error") is not None
        kind = "failed" if broken else "passed" if skipped is None else "xfailed" if skipped.get("type") == "pytest.xfail" else "skipped"
        found[kind] += 1
        if kind == "failed":
            found["names"].append(f"{case.get('classname')}::{case.get('name')}")
    found["seconds"] = float(suite.get("time") or 0)


def table(environments: list[Environment]) -> str:
    """In Markdown. One number where all orders agree, one for each where they do not."""
    lines = ["| Python | environment | passed | failed | skipped | known mistakes | seconds |", "|---|---|---|---|---|---|---|"]
    for one in environments:
        one.runs.sort(key=lambda run: int(run["order"]))
        cells = []
        for key in ("passed", "failed", "skipped", "xfailed", "seconds"):
            numbers = [f"{run[key]:.0f}" for run in one.runs]
            cells.append(numbers[0] if len(set(numbers)) == 1 else " / ".join(numbers))
        lines.append(f"| {one.release} | {one.kind} | {' | '.join(cells)} |")
    for one in environments:
        lines += [f"\n{one.release} {one.kind}: {remark}" for remark in one.troubles + one.remarks]
        lines += [f"\n{one.release} {one.kind}, order {run['order']}: {name}" for run in one.runs for name in run["names"]]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--versions", default=VERSIONS, help=f"default: {VERSIONS}. Such as 3.12, for its newest release, or 3.12.0")
    parser.add_argument("--only", metavar="3.10-bare,...", help="only these environments")
    parser.add_argument("--orders", type=int, default=3, metavar="N", help="how often the tests run, each time in another order. 0: not at all (default 3)")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 2, metavar="N", help="how much runs at once (default: one for each processor)")
    parser.add_argument("--wine", action="store_true", help="the Pythons for Windows")
    parser.add_argument("--new", action="store_true", help="make the environments again")
    parser.add_argument("--home", type=Path, default=ROOT / "runs" / "pythons", metavar="DIR")
    arguments = parser.parse_args()
    began, home = time.monotonic(), arguments.home.resolve()
    home.mkdir(parents=True, exist_ok=True)
    uv = fetch_uv(home)
    environments = [Environment(version, kind, home) for version in arguments.versions.split(",") for kind in EXTRAS]
    if arguments.only:
        environments = [one for one in environments if one.name in arguments.only.split(",")]
    pythons = {version: fetch_python(uv, home, version, arguments.wine) for version in dict.fromkeys(one.version for one in environments)}
    with ThreadPoolExecutor(max(1, arguments.jobs)) as pool:
        for some in (environments[:1], environments[1:]):       # One alone at first: all of them write the same folder with the name and the version of the package
            list(pool.map(lambda one: prepare(one, uv, pythons[one.version], arguments.wine, arguments.new), some))
        list(pool.map(look, environments))
        inside = own_network()
        list(pool.map(lambda pair: test(pair[0], pair[1], inside), [(one, number) for number in range(1, arguments.orders + 1) for one in environments]))
    if arguments.wine:
        for one in environments:
            subprocess.run(["wineserver", "-k"], env=one.variables, stdin=subprocess.DEVNULL, capture_output=True)
    print(table(environments))
    print(f"\n{time.monotonic() - began:.0f} seconds for all of it, {arguments.jobs} at once.")
    return 1 if any(one.troubles or any(run["failed"] for run in one.runs) for one in environments) else 0


if __name__ == "__main__":
    sys.exit(main())
