# AGENT-NOTES

- Bootstrap uv: `curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$HOME/.local/bin" sh`; add `$HOME/.local/bin` to PATH.
- Python: `uv python install 3.14.11` (pinned in `.python-version`). 3.14.2 breaks pytest-homeassistant recorder fixtures: `mock.patch(autospec=True)` evaluates lazy annotations → `NameError: Recorder`.
- Install: `uv sync --locked`. Test: `uv run pytest --cov=custom_components.power_outage_forecast --cov-report=term-missing`.
- Lint: `uv run ruff check . && uv run ruff format --check . && uv run mypy custom_components/power_outage_forecast`.
- Hooks: `pre-commit install && pre-commit install --hook-type pre-push` (pytest runs on pre-push).
- Test stack is `pytest-homeassistant` (core-managed), not the abandoned `pytest-homeassistant-custom-component`; never install both.
- HA 2026.12 validates with probatio: import `probatio as vol` (aliasing `voluptuous` works at runtime but fails mypy).
- Recorder fixtures: request `recorder_mock` before `hass`; do not add an autouse fixture that depends on `hass`.
- With `freezer`, HTTP auth tokens expire: call diagnostics functions directly instead of through `hass_client`.
- gitleaks default allowlist ignores low-entropy fake tokens (`AbCdEf…`): use a random-looking token when testing the webhook rule.
- `tests/fixtures/synthetic_grid_history.csv` is derived from private data (entity renamed, time-shifted, rounded to seconds); never commit the original CSV.
