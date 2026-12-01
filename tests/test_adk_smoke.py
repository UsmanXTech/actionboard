"""ADK smoke test (Step 0 of IMPLEMENTATION_PLAN.md).

Tier (a) only: offline construction. No API key is set, no network call is
made, and the model is never invoked (`Runner.run_async` is NOT called).
Verifies, against the installed google-adk==2.15.1:
  - clean imports of LlmAgent, SequentialAgent, Runner, InMemorySessionService
  - plain Python functions are accepted as ADK tools (tools list accepts
    Callable; FunctionTool(func) is the explicit wrapper)
  - LlmAgent accepts output_schema (structured output mechanism)
  - SequentialAgent preserves sub-agent order
  - Runner + InMemorySessionService construct, and a session can be created
    both via the awaited coroutine (create_session) and create_session_sync
"""

import asyncio

import pytest
from pydantic import BaseModel


def _echo_tool(text: str) -> str:
    """Minimal plain-function tool, mirroring the agent_tools.py shape."""
    return f"echo:{text}"


class _EchoOutput(BaseModel):
    text: str


@pytest.fixture(autouse=True)
def _no_api_key(monkeypatch):
    # ADK's google-genai client reads GOOGLE_API_KEY first, GEMINI_API_KEY
    # second; both must be absent for a true offline smoke test.
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)


def test_adk_smoke_offline_construction_without_key():
    from google.adk.agents import LlmAgent, SequentialAgent
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService

    planner = LlmAgent(
        name="planner",
        model="gemini-2.5-flash",
        instruction="Plan the extraction.",
        tools=[_echo_tool],
        output_schema=_EchoOutput,
    )
    extractor = LlmAgent(
        name="extractor",
        model="gemini-2.5-flash",
        instruction="Extract candidate tasks.",
        tools=[_echo_tool],
    )
    validator = LlmAgent(
        name="validator",
        model="gemini-2.5-flash",
        instruction="Validate candidate tasks.",
        tools=[_echo_tool],
    )
    pipeline = SequentialAgent(
        name="actionboard_pipeline",
        sub_agents=[planner, extractor, validator],
    )
    assert [a.name for a in pipeline.sub_agents] == [
        "planner",
        "extractor",
        "validator",
    ]
    assert planner.output_schema is _EchoOutput
    assert _echo_tool in planner.tools

    session_service = InMemorySessionService()
    runner = Runner(
        app_name="actionboard",
        agent=pipeline,
        session_service=session_service,
    )
    assert runner.agent is pipeline

    # create_session is a coroutine in google-adk 2.15.1: await it.
    session = asyncio.run(
        session_service.create_session(
            app_name="actionboard", user_id="smoke-test-user"
        )
    )
    assert session.app_name == "actionboard"
    assert session.user_id == "smoke-test-user"
    assert session.id

    # ... and the sync variant exists and works too.
    sync_session = session_service.create_session_sync(
        app_name="actionboard", user_id="smoke-test-user"
    )
    assert sync_session.id
    assert sync_session.id != session.id
