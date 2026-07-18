from app.core.config import get_settings
from app.gateway.bybit_client import BybitClient


def test_client_creation():
    settings = get_settings()
    client = BybitClient(settings)

    assert client is not None
    assert client._settings == settings
    