#!/bin/sh
# TEMPORARY (owner decision 2026-12-16): Home Assistant 2026.12.0 lane, kept only while the owner still runs
# 2026.12.0. Remove this script, its Jenkinsfile stage and the 2026.12.0 rows of README.md and docs/core.md, and
# raise hacs.json back to 2026.12.2, once that installation is upgraded.
#
# Runs as root in the pinned Python container with the workspace at /src: the full pytest suite against exact
# homeassistant/pytest-homeassistant 2026.12.0 in a disposable venv outside the checkout. 2026.12.0 has no
# meteorjson-orjson shim, so it needs the real orjson 3.13.0 (four unpatched CVEs): test-only, synthetic data, and
# deliberately not in a committed lockfile. Transitive dependencies resolve on each run (Home Assistant pins most
# of them exactly); a failure that is not in the tests may be resolution drift.
set -eu
VENV=/tmp/ha-2026.12.0
trap 'rm -rf "$VENV"; chown -R "$OWNER" /src' EXIT
pip install --quiet --root-user-action=ignore "uv==${UV_VERSION}"
# --no-config: the project's [tool.uv] exclude-dependencies (orjson) must not apply to this lane.
uv venv --quiet --no-config --python "$(command -v python3)" "$VENV"
# No lockfile here: --exclude-newer keeps the resolution reproducible and blocks fresh
# releases. Builds stay allowed: pyric and habluetooth ship no wheel for this image.
VIRTUAL_ENV="$VENV" uv pip install --quiet --no-config \
  --exclude-newer 2026-12-16T00:00:00Z \
  homeassistant==2026.12.0 pytest-homeassistant==2026.12.0 orjson==3.13.0
VIRTUAL_ENV="$VENV" uv pip check --no-config
"$VENV/bin/python" - <<'PY'
import importlib.metadata as md

import orjson
from homeassistant.const import __version__

assert __version__ == "2026.12.0", __version__
assert md.version("pytest-homeassistant") == "2026.12.0"
assert orjson.__name__ == "orjson" and "meteorjson" not in (orjson.__file__ or ""), orjson.__file__
try:
    md.version("meteorjson-orjson")
except md.PackageNotFoundError:
    pass
else:
    raise AssertionError("meteorjson-orjson must not be installed in the 2026.12.0 lane")
print("Home Assistant", __version__, "with orjson", md.version("orjson"))
PY
cd /src
"$VENV/bin/python" -m pytest -q -p no:cacheprovider --junitxml=reports/junit-ha-2026.12.0.xml
