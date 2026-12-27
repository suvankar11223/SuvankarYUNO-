import httpx

from yuno.providers import OpenAICompatibleProvider, ProviderConfig


def test_provider_classifies_rate_limit_as_retryable():
    provider = OpenAICompatibleProvider(ProviderConfig("http://localhost/v1", "test"))
    error = provider._http_error(
        httpx.HTTPStatusError(
            "limited", request=httpx.Request("POST", "http://localhost"), response=httpx.Response(429)
        )
    )
    assert error.retryable


def test_provider_classifies_server_error_as_retryable():
    provider = OpenAICompatibleProvider(ProviderConfig("http://localhost/v1", "test"))
    error = provider._http_error(
        httpx.HTTPStatusError(
            "down", request=httpx.Request("POST", "http://localhost"), response=httpx.Response(503)
        )
    )
    assert error.retryable


def test_provider_does_not_retry_auth_error():
    provider = OpenAICompatibleProvider(ProviderConfig("http://localhost/v1", "test"))
    error = provider._http_error(
        httpx.HTTPStatusError(
            "unauthorized", request=httpx.Request("POST", "http://localhost"), response=httpx.Response(401)
        )
    )
    assert not error.retryable
