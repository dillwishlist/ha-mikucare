"""Tests for Miku Care utils."""
import base64
import json

import pytest

from custom_components.mikucare.util import get_unverified_claims
from custom_components.mikucare.util import snake_case_to_title_space


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _token(claims) -> str:
    return f"{_b64(b'{}')}.{_b64(json.dumps(claims).encode())}.sig"


def _token_raw(payload: bytes) -> str:
    return f"a.{_b64(payload)}.c"


def test_snake_case_to_title_space():
    assert snake_case_to_title_space("night_light") == "Night Light"


@pytest.mark.parametrize("exp", [1, 1700000000, 12345678901])
def test_valid_token(exp):
    assert get_unverified_claims(_token({"exp": exp, "sub": "a?b>c"})) == {
        "exp": exp,
        "sub": "a?b>c",
    }


def test_missing_padding_restored():
    token = _token({"exp": 1})
    assert "=" not in token
    assert get_unverified_claims(token)["exp"] == 1


@pytest.mark.parametrize("token", ["", "abc", "a.b", "a.b.c.d"])
def test_wrong_segment_count(token):
    with pytest.raises(ValueError, match="3 dot-separated"):
        get_unverified_claims(token)


def test_bad_base64():
    with pytest.raises(ValueError, match="payload"):
        get_unverified_claims("a.b.c")


def test_non_json():
    with pytest.raises(ValueError, match="payload"):
        get_unverified_claims(_token_raw(b"not json"))


def test_non_utf8():
    with pytest.raises(ValueError, match="payload"):
        get_unverified_claims(_token_raw(b"\xff\xfe\xfd"))


def test_non_dict():
    with pytest.raises(ValueError, match="not an object"):
        get_unverified_claims(_token_raw(b"[1]"))
