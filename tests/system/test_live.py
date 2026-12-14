import os

import pytest

from booksy.llm import LLM
from booksy.main import run

pytestmark = pytest.mark.skipif(
    not (os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")) or not os.environ.get("BOOKSY_LIVE"),
    reason="needs an API key and BOOKSY_LIVE=1",
)


def test_live_run(data_csv, tmp_path):
    r = run(data_csv, tmp_path, LLM())
    assert len(r["kept"]) == 5
    assert sum(b["decision"] == "drop" for b in r["books"]) == 15
    assert len(list((tmp_path / "emails").glob("*.md"))) == 15
