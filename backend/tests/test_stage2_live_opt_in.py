"""Opt-in live LLM provider integration test.

Run manually only after configuring credentials in .env or environment variables:
  $env:RUN_LIVE_LLM_TESTS="1"; $env:PYTHONPATH="backend"; .\\.venv\\Scripts\\python.exe -m pytest backend\\tests\\test_stage2_live_opt_in.py -v
"""

from __future__ import annotations

import os

import pytest

from app.llm.provider_factory import create_provider


@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_LLM_TESTS") != "1",
    reason="Opt-in live LLM test: set RUN_LIVE_LLM_TESTS=1 after configuring .env credentials.",
)
def test_live_provider_connection_and_decision() -> None:
    provider = create_provider()
    conn_result = provider.test_connection()
    assert conn_result.selected_action

    decision = provider.decide_action("Find five songs by A. R. Rahman.")
    assert decision.selected_action == "search_local_tracks"
    assert decision.target_count == 5
