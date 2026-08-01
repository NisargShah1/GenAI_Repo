import pytest
from session.session_manager import SessionManager
from memory.memory_manager import MemoryManager
from workflow.adk_runner import TokenUsage
import workflow.adk_runner as adk_runner
from agents.coordinator import Coordinator
from session import active_session
from session.models import Task

def test_token_usage_cached_tokens():
    usage = TokenUsage()
    
    class DummyMetadata:
        prompt_token_count = 100
        thoughts_token_count = 50
        candidates_token_count = 20
        cached_content_token_count = 80
        total_token_count = 170

    usage.add(DummyMetadata())
    assert usage.input_tokens == 100
    assert usage.thoughts_tokens == 50
    assert usage.output_tokens == 20
    assert usage.cached_tokens == 80
    assert usage.total_tokens == 170


def test_adk_runner_context_cache_config_follows_flag(monkeypatch):
    agent = adk_runner.Agent(name="cache_test", model="gemini-2.5-flash", instruction="test")

    monkeypatch.setattr(adk_runner, "ENABLE_CONTEXT_CACHE", True)
    enabled_manager = adk_runner.ADKRunnerManager()
    enabled_runner = enabled_manager._get_runner(agent)
    assert enabled_runner.context_cache_config is not None
    assert enabled_runner.context_cache_config.min_tokens == 2048

    monkeypatch.setattr(adk_runner, "ENABLE_CONTEXT_CACHE", False)
    disabled_manager = adk_runner.ADKRunnerManager()
    disabled_runner = disabled_manager._get_runner(agent)
    assert disabled_runner.context_cache_config is None

def test_stage_targeted_memory():
    sm = SessionManager("sqlite:///:memory:")
    mm = MemoryManager(sm)
    
    sprint_id = sm.create_sprint("Build test service")
    
    # Save results for different stages
    mm.save_task_result(sprint_id, task_id=1, stage="REQUIREMENTS", agent="requirement_agent", title="Req Task", output="Requirement doc content")
    mm.save_task_result(sprint_id, task_id=2, stage="CODING", agent="coding_agent", title="Coding Task", output="Source code implementation")
    mm.save_task_result(sprint_id, task_id=3, stage="DOCUMENTATION", agent="documentation_agent", title="Docs Task", output="API documentation")
    
    # Context for TESTING stage should pull REQUIREMENTS and CODING, but not DOCUMENTATION
    testing_context = mm.get_stage_context(sprint_id, "TESTING")
    assert "Requirement doc content" in testing_context
    assert "Source code implementation" in testing_context
    assert "API documentation" not in testing_context

def test_dag_task_creation():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("DAG Test Sprint")
    
    t1_id = sm.add_task(sprint_id, title="Requirement Task", agent="requirement_agent", stage="REQUIREMENTS", depends_on=[])
    t2_id = sm.add_task(sprint_id, title="Testing Task", agent="testing_agent", stage="TESTING", depends_on=["Requirement Task"])
    
    db = sm.get_db()
    from session.models import Task
    t2 = db.query(Task).filter(Task.id == t2_id).first()
    assert t2.stage == "TESTING"
    assert "Requirement Task" in t2.depends_on


def _coordinator(sm, executor=None):
    coordinator = Coordinator.__new__(Coordinator)
    coordinator.session_manager = sm
    coordinator.executor = executor
    coordinator.memory_manager = MemoryManager(sm)
    return coordinator


def test_stage_dependency_blocks_coding_until_design_is_complete():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("Lifecycle")
    sm.add_task(sprint_id, "Requirements", "requirement_agent", stage="REQUIREMENTS")
    design_id = sm.add_task(sprint_id, "Design", "design_agent", stage="DESIGN")
    coding_id = sm.add_task(sprint_id, "Code", "coding_agent", stage="CODING", depends_on=[])
    db = sm.get_db()
    from session.models import Task
    db.query(Task).filter(Task.id == design_id).update({"status": "PENDING"})
    db.query(Task).filter(Task.id == coding_id).update({"status": "PENDING"})
    db.commit()
    coordinator = _coordinator(sm)
    assert coding_id not in [task.id for task in coordinator._resolve_ready_tasks(sprint_id)]
    db.query(Task).filter(Task.title == "Requirements").update({"status": "COMPLETED"})
    db.query(Task).filter(Task.title == "Design").update({"status": "COMPLETED"})
    db.commit()
    assert [task.id for task in coordinator._resolve_ready_tasks(sprint_id)] == [coding_id]


def test_same_stage_tasks_are_ready_in_parallel_and_explicit_deps_are_tolerant():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("Parallel")
    first = sm.add_task(sprint_id, "First Task", "requirement_agent", stage="REQUIREMENTS")
    second = sm.add_task(sprint_id, "Second Task", "requirement_agent", stage="REQUIREMENTS", depends_on=[str(first)])
    db = sm.get_db()
    from session.models import Task
    db.query(Task).filter(Task.id == first).update({"status": "COMPLETED"})
    db.commit()
    coordinator = _coordinator(sm)
    assert [task.id for task in coordinator._resolve_ready_tasks(sprint_id)] == [second]
    db.query(Task).filter(Task.id == second).update({"status": "PENDING", "depends_on": '[" first task "]'})
    db.commit()
    assert [task.id for task in coordinator._resolve_ready_tasks(sprint_id)] == [second]


def test_rejection_feedback_is_saved_to_memory():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("Feedback")
    request_id = sm.create_approval_request(sprint_id, "write_file", {"path": "x", "content": "x"})
    coordinator = _coordinator(sm)
    coordinator.reject_action(request_id, "Please add validation")
    records = sm.get_memories(sprint_id, type="feedback")
    assert len(records) == 1
    assert records[0].content == "Please add validation"


def test_full_dag_isolates_failure_and_leaves_dependents_waiting():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("Failure isolation")
    good_id = sm.add_task(sprint_id, "Good", "requirement_agent", stage="REQUIREMENTS")
    bad_id = sm.add_task(sprint_id, "Bad", "requirement_agent", stage="REQUIREMENTS")
    dependent_id = sm.add_task(sprint_id, "Design", "design_agent", stage="DESIGN")
    active_session.active_sprint_id = sprint_id

    class FakeExecutor:
        def execute_task(self, sprint_id, task_id, context, event_callback=None):
            if task_id == bad_id:
                raise RuntimeError("simulated failure")
            db = sm.get_db()
            task = db.query(Task).filter(Task.id == task_id).first()
            task.status = "COMPLETED"
            db.commit()
            return "ok"

    coordinator = _coordinator(sm, FakeExecutor())
    result = coordinator.execute_sprint_dag(max_workers=2)
    statuses = {task.id: task.status for task in sm.get_db().query(Task).all()}
    assert statuses[good_id] == "COMPLETED"
    assert statuses[bad_id] == "FAILED"
    assert statuses[dependent_id] == "WAITING_DEPENDENCY"
    assert "Failed Task" in result
    active_session.active_sprint_id = None


def test_execute_next_pending_task_completes_with_stubbed_executor():
    sm = SessionManager("sqlite:///:memory:")
    sprint_id = sm.create_sprint("Single wave")
    task_id = sm.add_task(sprint_id, "Run task", "requirement_agent", stage="REQUIREMENTS")
    active_session.active_sprint_id = sprint_id

    class FakeExecutor:
        def execute_task(self, sprint_id, task_id, context, event_callback=None):
            db = sm.get_db()
            task = db.query(Task).filter(Task.id == task_id).first()
            task.status = "COMPLETED"
            task.output = "stubbed output"
            db.commit()
            return task.output

    coordinator = _coordinator(sm, FakeExecutor())
    result = coordinator.execute_next_pending_task()
    assert "Completed Task" in result
    assert sm.get_db().query(Task).filter(Task.id == task_id).first().status == "COMPLETED"
    active_session.active_sprint_id = None
