# Miku Care

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]](LICENSE)

[![pre-commit][pre-commit-shield]][pre-commit]
[![Black][black-shield]][black]

[![hacs][hacsbadge]][hacs]
[![Project Maintenance][maintenance-shield]][user_profile]

[![Community Forum][forum-shield]][forum]

Maintained fork of [amosyuen/ha-mikucare](https://github.com/amosyuen/ha-mikucare), updated for current Home Assistant releases.

> **Important:** This is an unofficial integration. It is not affiliated with
> or endorsed by Miku, and it is not a medical device. It depends on Miku's
> cloud, and readings can be up to 3 minutes old. Do not use it as a safety
> alarm for a child's breathing.

## Requirements

- Home Assistant 2024.11 or newer
- A Miku account (the email and password you use in the Miku app)

## Functionality

This integration gives basic functionality for the Miku Care baby monitors.

### Sensors

These sensors are added for each device. Analytics arrive over a cloud websocket about once a minute; device status is polled every minute.

| Sensor          | Description                                   |
| --------------- | --------------------------------------------- |
| breaths         | Breaths per minute (BPM)                      |
| humidity        | Relative humidity (%)                         |
| illuminance_avg | Average illuminance (lux)                     |
| illuminance_max | Max illuminance (lux)                         |
| illuminance_min | Min illuminance (lux)                         |
| sound_avg       | Average sound level (non-standard units)      |
| sound_max       | Max sound level (non-standard units)          |
| sound_min       | Min sound level (non-standard units)          |
| speaker_state   | `none`, `music`, `streaming`                  |
| state           | `away`, `movement`, `no_movement`, `sleeping` |
| temperature     | Temperature (shown in your HA unit system)    |
| algorithm_state | Raw algorithm state (`unknown` on some units) |
| crib_state      | Raw crib state (`unknown` on some units)      |

### Binary sensors

| Binary sensor | Description                                        |
| ------------- | -------------------------------------------------- |
| power         | On when the monitor is active, off when in standby |

> Before 1.2.0, `power` was a read-only `switch`. The old switch entities are
> removed automatically; update automations to use `binary_sensor.*_power`.

### Availability

- If the Miku cloud can't be reached, entities show **unavailable** rather
  than their last value.
- If the cloud reports the monitor itself as offline (unplugged or off
  Wi-Fi), its entities also show **unavailable**. Before 1.2.1 they showed
  `unknown`.
- Readings older than 3 minutes are cleared to `unknown`, and readings are
  also cleared while the monitor is in standby. `state` never keeps
  reporting `sleeping` after the data stops.
- If the cloud is down when Home Assistant starts, the integration shows
  "Retrying setup" and connects once the cloud is reachable again.

For sleep automations, treat `unavailable`/`unknown` as "no change", and
debounce `state` (for example, a template binary sensor with `delay_on` and
`delay_off`), so short moves and outages don't end a sleep.

## Installation

### HACS

1. Install [HACS](https://hacs.xyz/)
2. Open HACS, click the 3 dots in the top right, then "Custom repositories"
3. Add repository https://github.com/dillwishlist/ha-mikucare with type `Integration`
4. Search HACS for "Miku Care" and download it
5. Restart Home Assistant
6. Go to Settings → Devices & Services
7. Click "+ Add Integration"
8. Search for "Miku Care" and sign in with your Miku account
9. If Miku sends an SMS code, enter it on the next screen

### Manual

1. Using the tool of choice open the directory (folder) for your [HA configuration](https://www.home-assistant.io/docs/configuration/) (where you find `configuration.yaml`).
2. If you do not have a `custom_components` directory (folder) there, you need to create it.
3. In the `custom_components` directory (folder) create a new folder called `mikucare`.
4. Download _all_ the files from the `custom_components/mikucare/` directory (folder) in this repository.
5. Place the files you downloaded in the new directory (folder) you created.
6. Restart Home Assistant
7. Go to Settings → Devices & Services
8. Click "+ Add Integration"
9. Search for "Miku Care" and sign in with your Miku account

## Troubleshooting

- **Asked for an SMS code again:** Home Assistant shows a re-authentication
  prompt under Settings → Devices & Services. Sign in with the same Miku
  account and enter the new code. Signing in as a different account is
  refused; add it as a new integration instead.
- **Debug logs:** add this to `configuration.yaml` and restart. Debug logs
  don't include passwords or tokens, but they do include device IDs and
  monitor state. Review and redact them before posting publicly.

  ```yaml
  logger:
    logs:
      custom_components.mikucare: debug
  ```

## Contributions are welcome!

If you want to contribute to this please read the [Contribution guidelines](https://github.com/dillwishlist/ha-mikucare/blob/main/CONTRIBUTING.md)

## Credits

Original integration by [@amosyuen](https://github.com/amosyuen).

This project was generated from [@oncleben31](https://github.com/oncleben31)'s [Home Assistant Custom Component Cookiecutter](https://github.com/oncleben31/cookiecutter-homeassistant-custom-component) template.

Code template was mainly taken from [@Ludeeus](https://github.com/ludeeus)'s [integration_blueprint][integration_blueprint] template

---

[integration_blueprint]: https://github.com/custom-components/integration_blueprint
[black]: https://github.com/psf/black
[black-shield]: https://img.shields.io/badge/code%20style-black-000000.svg?style=for-the-badge
[commits-shield]: https://img.shields.io/github/commit-activity/y/dillwishlist/ha-mikucare.svg?style=for-the-badge
[commits]: https://github.com/dillwishlist/ha-mikucare/commits/main
[hacs]: https://hacs.xyz
[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge
[forum-shield]: https://img.shields.io/badge/community-forum-brightgreen.svg?style=for-the-badge
[forum]: https://community.home-assistant.io/
[license-shield]: https://img.shields.io/github/license/dillwishlist/ha-mikucare.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-%40dillwishlist-blue.svg?style=for-the-badge
[pre-commit]: https://github.com/pre-commit/pre-commit
[pre-commit-shield]: https://img.shields.io/badge/pre--commit-enabled-brightgreen?style=for-the-badge
[releases-shield]: https://img.shields.io/github/release/dillwishlist/ha-mikucare.svg?style=for-the-badge
[releases]: https://github.com/dillwishlist/ha-mikucare/releases
[user_profile]: https://github.com/dillwishlist
