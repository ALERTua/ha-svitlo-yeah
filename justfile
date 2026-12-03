# https://github.com/casey/just
set dotenv-load

# Set shell for non-Windows OSs:
set shell := ["powershell", "-c"]

# Set shell for Windows OSs:
set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

lint:
    uv run ruff format .
    uv run ruff check --fix
    uv run pre-commit run ty --all-files

pre:
    uv run pre-commit run --all-files

pre-update:
    uv run pre-commit autoupdate

install:
    uv sync --all-groups

upgrade:
    uv sync --all-groups --upgrade

test:
    uv run pytest

test_e2e:
    uv run pytest -m e2e

# Run the tests against the minimum Home Assistant of hacs.json, before a release
test_min_ha *args:
    uv run python script/test_min_ha.py {{args}}

uv-outdated *args:
    uv tree -d 1 --universal --outdated {{args}}

cov:
    uv run pytest --cov=custom_components/svitlo_yeah --cov-report=term-missing --cov-fail-under=95

version VERSION:
    uv run script/update_version.py {{VERSION}}
    uv lock

# Show available commands
help:
    @just --list
