# AGENTS.md

Project rules for agents; install, build and test commands are in `AGENT-NOTES.md`.

- The required check is Jenkins (`Jenkinsfile`): gitleaks, pre-commit (ruff, mypy), pytest with coverage, code
  scanners and the SonarQube quality gate. GitHub Actions runs only HACS and hassfest validation.
- The repository is public: never commit private data (the owner's grid history CSV, home address, coordinates,
  webhook URLs). Test data is synthetic (`tests/fixtures/`), and `.gitleaks.toml` guards webhook URLs.
- `tests/fixtures/` keeps its bytes (the CSV has CRLF endings, as Home Assistant exports it).
- Version: `manifest.json` and `pyproject.toml` carry the same version as the release tag; see the release section
  of `docs/core.md`.
- User-facing strings change in `translations/en.json` and `translations/uk.json` together.
