# Power Outage Forecast

Home Assistant custom integration that builds a weekly power outage forecast
(7 days x 48 half-hours) from the Recorder history of your grid sensor. It runs
locally and is configured in the UI.

- Setup, update, uninstall, algorithm and troubleshooting: [docs/core.md](docs/core.md)
- Acceptance status: [docs/acceptance.md](docs/acceptance.md)

The forecast is a weighted historical frequency, not a guarantee.

License: [MIT](LICENSE)
