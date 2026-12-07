import pytest
from bf4ps.production_hosts import resolve_request_interval


def test_default_and_override():
    assert resolve_request_interval({}) == 4.0
    assert resolve_request_interval({"BF4PS_REQUEST_INTERVAL_SECONDS": "6"}) == 6.0


@pytest.mark.parametrize("value", ["0", "3.9", "nan", "inf", "61", "invalid"])
def test_invalid_spacing(value):
    with pytest.raises(ValueError):
        resolve_request_interval({"BF4PS_REQUEST_INTERVAL_SECONDS": value})
