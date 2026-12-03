# /// script
# dependencies = []
# ///
"""
Run the tests against the minimum Home Assistant release of hacs.json.

The run takes a few minutes, so it runs before a release, not in pre-commit. It
copies the integration and the tests to .cache/min-ha/<version> and installs
that Home Assistant release with the pytest-homeassistant release of the same
version there. pytest-homeassistant has no release before 2026.11, so the
minimum cannot be older. The repository stays as it is. The extra arguments go
to pytest, for example -x.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PYPI = "https://pypi.org/pypi"
TEST_PACKAGE = "pytest-homeassistant"
COPIED_FOLDERS = ("custom_components", "tests", "blueprints", "icons")
COPIED_FILES = ("conftest.py", "README.md")


def _on_pypi(package: str, version: str) -> bool:
    """Return True when PyPI has this release of the package."""
    # The URL is a fixed https address of PyPI
    url = f"{PYPI}/{package}/{version}/json"
    try:
        with urllib.request.urlopen(url, timeout=30):  # noqa: S310
            return True
    except urllib.error.HTTPError as err:
        if err.code == 404:  # noqa: PLR2004
            return False
        raise


def _copy_project(target: Path) -> None:
    """Copy the integration and the tests."""
    if target.exists():
        for name in (*COPIED_FOLDERS, *COPIED_FILES):
            path = target / name
            if path.is_dir():
                shutil.rmtree(path)
            path.unlink(missing_ok=True)
    target.mkdir(parents=True, exist_ok=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in COPIED_FOLDERS:
        shutil.copytree(REPO / name, target / name, ignore=ignore)
    for name in COPIED_FILES:
        shutil.copy2(REPO / name, target / name)


def _write_pyproject(target: Path, ha_version: str) -> None:
    """Write a project with the old releases and the pytest settings of the repo."""
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    requires_python = re.search(r"^requires-python = .*$", pyproject, re.MULTILINE)
    start = pyproject.index("[tool.pytest.ini_options]")
    end = pyproject.index("\n[", start + 1)
    text = (
        "[project]\n"
        'name = "min-ha-check"\n'
        'version = "0"\n'
        f"{requires_python.group(0)}\n"
        "dependencies = [\n"
        f'    "homeassistant=={ha_version}",\n'
        f'    "{TEST_PACKAGE}=={ha_version}",\n'
        '    "freezegun",\n'
        "]\n\n"
        f"{pyproject[start:end]}\n"
    )
    (target / "pyproject.toml").write_text(text, encoding="utf-8", newline="\n")


def main() -> int:
    """Install the minimum Home Assistant release and run the tests against it."""
    hacs = json.loads((REPO / "hacs.json").read_text(encoding="utf-8"))
    ha_version = hacs["homeassistant"]
    if not _on_pypi(TEST_PACKAGE, ha_version):
        message = f"PyPI has no {TEST_PACKAGE}=={ha_version}"
        raise SystemExit(message)
    sys.stdout.write(f"Home Assistant {ha_version} with {TEST_PACKAGE} {ha_version}\n")
    sys.stdout.flush()

    target = REPO / ".cache" / "min-ha" / ha_version
    _copy_project(target)
    _write_pyproject(target, ha_version)

    # The Python of the project venv, so that both runs use the same interpreter.
    # A list goes to uv without a shell; uv comes from the PATH of the developer.
    python = subprocess.run(
        ["uv", "python", "find"],  # noqa: S607
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    # just runs this script in the project venv, and uv warns when VIRTUAL_ENV
    # names another venv than the one of the copy
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"}
    sync = subprocess.run(  # noqa: S603
        ["uv", "sync", "--no-install-project", "--python", python],  # noqa: S607
        cwd=target,
        env=env,
        check=False,
    )
    if sync.returncode:
        return sync.returncode
    tests = subprocess.run(  # noqa: S603
        ["uv", "run", "--no-sync", "pytest", "-p", "no:cacheprovider", *sys.argv[1:]],  # noqa: S607
        cwd=target,
        env=env,
        check=False,
    )
    return tests.returncode


if __name__ == "__main__":
    sys.exit(main())
