import pytest
from session.session_manager import SessionManager
from memory.memory_manager import MemoryManager
from workflow.adk_runner import TokenUsage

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

def test_stage_targeted_memory():
    sm = SessionManager()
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
    sm = SessionManager()
    sprint_id = sm.create_sprint("DAG Test Sprint")
    
    t1_id = sm.add_task(sprint_id, title="Requirement Task", agent="requirement_agent", stage="REQUIREMENTS", depends_on=[])
    t2_id = sm.add_task(sprint_id, title="Testing Task", agent="testing_agent", stage="TESTING", depends_on=["Requirement Task"])
    
    db = sm.get_db()
    from session.models import Task
    t2 = db.query(Task).filter(Task.id == t2_id).first()
    assert t2.stage == "TESTING"
    assert "Requirement Task" in t2.depends_on
