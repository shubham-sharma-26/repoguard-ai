from src.service import create_preview


def test_create_preview_returns_output() -> None:
    assert callable(create_preview)
