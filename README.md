# Power Outage Forecast

[![](https://img.shields.io/badge/python-3.14.11-green)](https://www.python.org/) [![](https://img.shields.io/badge/home--assistant-2026.12.2-green)](https://www.home-assistant.io/) ![](https://img.shields.io/badge/cleanup-2026--12--16-blue) [![](https://img.shields.io/badge/repo--cleanup--audit-v1.1.0-blueviolet)](https://github.com/ute-workspace/agent-standards/blob/752b8e0c6e61a985564b3d13d782af06947f95cc/skills/repo-cleanup-audit/SKILL.md) <!-- repo-cleanup-audit -->

Home Assistant custom integration that builds a weekly power outage forecast
(7 days x 48 half-hours) from the Recorder history of your grid sensor. It runs
locally and is configured in the UI.

- Setup, update, uninstall, algorithm and troubleshooting: [docs/core.md](docs/core.md)
- Acceptance status: [docs/acceptance.md](docs/acceptance.md)

The forecast is a weighted historical frequency, not a guarantee.

## Development

Install, lint and test commands are in [AGENT-NOTES.md](AGENT-NOTES.md):
`uv sync --locked`, then `uv run pre-commit run --all-files` and `uv run pytest`.
Jenkins (`Jenkinsfile`) is the required check of every pull request; GitHub
Actions runs the HACS and hassfest validations. Security reports: [SECURITY.md](SECURITY.md).

License: [MIT](LICENSE)
