#!/bin/sh
# Lint and test stage of the Jenkinsfile, run as root in the pinned Python container with the workspace at /src:
# the pre-commit hooks (gitleaks has its own stage, ESLint runs in the Frontend stage: this image has no Node, pytest
# runs below), then pytest with coverage and a JUnit report.
set -eu
trap 'chown -R "$OWNER" /src' EXIT
git config --global --add safe.directory /src
pip install --quiet --root-user-action=ignore "uv==${UV_VERSION}"
uv sync --locked
SKIP=gitleaks,eslint uv run pre-commit run --all-files --show-diff-on-failure
uv run pytest --cov=custom_components.power_outage_forecast --cov-report=term-missing --cov-report=xml:coverage.xml \
  --junitxml=reports/junit.xml
