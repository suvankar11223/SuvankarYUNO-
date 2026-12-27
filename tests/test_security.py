from yuno.security import sign_identity, verify_identity


def test_signed_identity_round_trip():
    value = sign_identity("user123", "conversation456")
    assert verify_identity(value) == ("user123", "conversation456")


def test_tampered_identity_rejected():
    value = sign_identity("user123", "conversation456")
    assert verify_identity(value + "x") is None


def test_short_configured_cookie_secret_is_rejected(monkeypatch):
    import pytest

    from yuno.security import _load_secret

    monkeypatch.setenv("YUNO_COOKIE_SECRET", "too-short")
    with pytest.raises(ValueError):
        _load_secret()
