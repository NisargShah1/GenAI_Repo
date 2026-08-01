import pytest

from google.adk.tools.skill_toolset import SkillToolset

import workflow.executor as executor_module
from workflow.executor import Executor, SKILL_USAGE_GUIDANCE, ALL_TOOLS
from workflow.adk_runner import TokenUsage
from session.session_manager import SessionManager
from skills.registry import get_skill


class _StubMemoryManager:
    """Minimal memory manager double capturing nothing of interest."""

    def add_chat_message(self, *args, **kwargs):
        pass

    def save_decision(self, *args, **kwargs):
        pass

    def save_task_result(self, *args, **kwargs):
        pass

    def get_stage_context(self, *args, **kwargs):
        return ""


@pytest.fixture
def session_manager():
    return SessionManager("sqlite:///:memory:")


def _capture_agent(monkeypatch):
    """Patch the ADK runner so execute_task never hits Gemini and we can
    inspect the Agent that would have been executed."""
    captured = {}

    def fake_run(agent, prompt, sprint_id=None, user_id="default_user", **kwargs):
        captured["agent"] = agent
        captured["prompt"] = prompt
        return "done", TokenUsage(input_tokens=1, output_tokens=1, total_tokens=2)

    monkeypatch.setattr(executor_module, "run_agent_with_usage", fake_run)
    return captured


def _skill_toolsets(agent):
    return [t for t in agent.tools if isinstance(t, SkillToolset)]


def test_execute_task_exposes_skills_via_skilltoolset(session_manager, monkeypatch):
    captured = _capture_agent(monkeypatch)
    executor = Executor(session_manager, _StubMemoryManager())

    sprint_id = session_manager.create_sprint("Build a Spring Boot API")
    task_id = session_manager.add_task(
        sprint_id=sprint_id,
        title="Implement UserService",
        agent="coding_agent",
        description="Write the service layer.",
        skills_needed=["java-skill", "spring-skill"],
        sequence=0,
    )

    executor.execute_task(sprint_id, task_id)

    agent = captured["agent"]
    toolsets = _skill_toolsets(agent)

    # Exactly one SkillToolset carrying the two task-scoped skills.
    assert len(toolsets) == 1
    skill_names = {s.name for s in toolsets[0].skills}
    assert skill_names == {"java-skill", "spring-skill"}

    # Regular execution tools remain available alongside the SkillToolset.
    assert len(agent.tools) == len(ALL_TOOLS) + 1


def test_system_instruction_no_longer_inlines_skill_bodies(session_manager, monkeypatch):
    captured = _capture_agent(monkeypatch)
    executor = Executor(session_manager, _StubMemoryManager())

    sprint_id = session_manager.create_sprint("Build a Spring Boot API")
    task_id = session_manager.add_task(
        sprint_id=sprint_id,
        title="Implement UserService",
        agent="coding_agent",
        description="Write the service layer.",
        skills_needed=["java-skill"],
        sequence=0,
    )

    executor.execute_task(sprint_id, task_id)

    instruction = captured["agent"].instruction
    java_skill = get_skill("java-skill")

    # The full skill body is NOT concatenated into the system prompt anymore...
    assert java_skill.instructions.strip() not in instruction
    # ...instead the agent is told to load skills on demand.
    assert SKILL_USAGE_GUIDANCE.strip() in instruction


def test_no_skills_means_no_skilltoolset(session_manager, monkeypatch):
    captured = _capture_agent(monkeypatch)
    executor = Executor(session_manager, _StubMemoryManager())

    sprint_id = session_manager.create_sprint("Plain requirement analysis")
    task_id = session_manager.add_task(
        sprint_id=sprint_id,
        title="Analyze requirements",
        agent="requirement_agent",
        description="No skills needed.",
        skills_needed=[],
        sequence=0,
    )

    executor.execute_task(sprint_id, task_id)

    agent = captured["agent"]
    assert _skill_toolsets(agent) == []
    assert SKILL_USAGE_GUIDANCE.strip() not in agent.instruction
    assert len(agent.tools) == len(ALL_TOOLS)
