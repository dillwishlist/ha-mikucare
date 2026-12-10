"""Miku Care Utils"""
import base64
import binascii
import json


def snake_case_to_title_space(str):
    return " ".join([w.title() for w in str.split("_")])


def get_unverified_claims(token):
    """Return the claims of a JWT without verifying its signature."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT: expected 3 dot-separated segments")
    payload = parts[1]
    payload += "=" * (-len(payload) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (binascii.Error, ValueError) as err:
        raise ValueError(f"Malformed JWT payload: {err}") from err
    if not isinstance(claims, dict):
        raise ValueError("Malformed JWT payload: claims are not an object")
    return claims
