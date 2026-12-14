from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent.parent / "data.csv"


@pytest.fixture
def data_csv() -> Path:
    return DATA
