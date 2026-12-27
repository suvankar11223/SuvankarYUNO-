from yuno.routing import choose_route, complexity_score


def test_private_always_local_even_when_cloud_available():
    route = choose_route(private=True, local_available=False, cloud_available=True, complexity=9)
    assert route.provider == "local" and route.degraded


def test_complex_normal_request_uses_cloud():
    route = choose_route(private=False, local_available=True, cloud_available=True, complexity=2)
    assert route.provider == "cloud"


def test_simple_request_prefers_local():
    route = choose_route(private=False, local_available=True, cloud_available=True, complexity=0)
    assert route.provider == "local"


def test_no_provider_is_degraded():
    assert choose_route(private=False, local_available=False, cloud_available=False, complexity=0).degraded


def test_complexity_is_deterministic():
    assert complexity_score("Compare and analyze these architectures? What is safer?") >= 2


def test_private_marker_detected_even_if_user_selects_normal():
    from yuno.privacy import is_private

    assert is_private("my password: hunter2", "normal") is True
    assert is_private("ordinary planning question", "normal") is False
