# Security Policy

## Reporting a vulnerability

Please report vulnerabilities privately. Do not open a public issue.

Use the "Report a vulnerability" button on the repository's Security tab, or go
directly to https://github.com/dillwishlist/ha-mikucare/security/advisories/new.

## Supported versions

Only the latest release is supported.

## Known scanner findings

The Cognito client ID and secret in `custom_components/mikucare/const.py` come
from Miku's public mobile app. They are not secrets this project controls and
can't be rotated here, so secret scanner reports about them are expected.
