# Comprehensive Implementation Plan - SDLC Multi-Agent System Upgrade

This plan consolidates all architectural enhancements:
1. **Parallel Task Execution (DAG)**: Multithreaded execution of independent sprint tasks via `ThreadPoolExecutor`, respecting task dependencies.
2. **Parallel Tool Dispatch**: Concurrent Python execution for Gemini's native parallel function calls.
3. **Real-Time Streamlit UI & Live Streaming**: Live task status board (`PENDING`, `WAITING_DEPENDENCY`, `IN_PROGRESS`, `COMPLETED`, `REJECTED`) and real-time streaming of agent thoughts, tool calls, and skill activations (`st.status`).
4. **Gemini Context Caching & Token Savings Telemetry**: Caching system instructions and skill contexts to track and display total tokens saved.
5. **Progressive Skill Disclosure (`SkillToolset`)**: Exposing task-scoped skills via `SkillToolset` so agents load full skill instructions on-demand via `load_skill` tool calls.
6. **Human-in-the-Loop Feedback Persistence & Tool Guarding**: Storing rejection feedback in `ApprovalRequest` and `MemoryRecord`, returning feedback directly to agents on tool rejection, and indexing feedback in vector memory.
7. **Stage-Targeted Long-Term Memory**: Storing task outputs with `sprint_id`, `task_id`, `stage`, and `agent` metadata, allowing downstream stages (e.g., `TESTING`) to fetch only necessary prerequisite outputs (e.g., `CODING` + `REQUIREMENTS`).

---

## User Review Required

> [!IMPORTANT]
> **Complete Integration**: This plan merges parallel execution, UI live updates, progressive skill disclosure, human-in-the-loop feedback handling, context caching token tracking, and stage-targeted long-term memory into a cohesive system design.

---

## Technical Architecture Overview

```mermaid
graph TD
    User([User / Streamlit UI]) --> Coordinator[Coordinator Agent]
    Coordinator --> DAG[DAG Parallel Executor]
    
    subgraph Parallel Execution Pool
        DAG -->|Ready Tasks| TaskThread1[Task Thread 1: Coding Agent]
        DAG -->|Ready Tasks| TaskThread2[Task Thread 2: Docs Agent]
        TaskThread1 -->|Waiting| TaskThread3[Task Thread 3: Testing Agent]
    end
    
    TaskThread1 --> Executor1[Task Executor]
    Executor1 -->|SkillToolset| SkillTool[Progressive Skill Loader]
    Executor1 -->|Cached Context| ContextCache[Gemini Context Cache]
    Executor1 -->|Tool Calls| ToolDispatcher[Parallel Tool Dispatcher]
    
    ToolDispatcher --> ApprovalCheck{Approval Required?}
    ApprovalCheck -->|Approved| RunTool[Execute Tool]
    ApprovalCheck -->|Rejected + Feedback| FeedbackMem[Store Feedback in DB & Vector Memory]
    
    Executor1 -->|Task Output + Stage Tag| LongTermMemory[(Long-Term Memory)]
    LongTermMemory -->|Stage Query| TaskThread3
    
    Executor1 -->|Live Events: Thoughts & Tool Calls| UIQueue[UI Event Stream Queue]
    UIQueue --> StreamlitUI[Streamlit Real-Time Dashboard]
```

---

## Detailed Component Changes

### 1. Database Schema & Models
#### [MODIFY] [models.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/session/models.py)
- **Task Model**:
  - `depends_on`: JSON array / comma-separated string of parent task titles/IDs.
  - `stage`: Stage identifier (`REQUIREMENTS`, `DESIGN`, `CODING`, `TESTING`, `DOCUMENTATION`).
  - `cached_tokens`: Integer field tracking tokens saved via Gemini Context Caching.
  - `status`: Supported values: `PENDING`, `WAITING_DEPENDENCY`, `IN_PROGRESS`, `COMPLETED`, `REJECTED`, `FAILED`.
- **MemoryRecord Model**:
  - Add `task_id` (ForeignKey to `tasks.id`, nullable=True) and `stage` string column.
- **ApprovalRequest Model**:
  - Ensure `feedback` field captures user revision notes on tool rejection.

---

### 2. Human-in-the-Loop Feedback & Guarding
#### [MODIFY] [approval.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/tools/approval.py)
- On tool rejection, return structured message containing user feedback: `"REJECTED: User rejected this action. Feedback: {req.feedback}"`.
#### [MODIFY] [session_manager.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/session/session_manager.py) & [memory_manager.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/memory/memory_manager.py)
- Automatically write rejection feedback into `MemoryRecord` (`type='feedback'`) and vector memory for semantic retrieval across sprints.

---

### 3. Stage-Targeted Long-Term Memory
#### [MODIFY] [memory_manager.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/memory/memory_manager.py)
- **`save_task_result(sprint_id, task_id, stage, agent, output)`**: Persists completed task outputs with explicit metadata.
- **`get_stage_context(sprint_id, target_stage)`**: Queries long-term memory for specific prerequisite outputs (e.g., `TESTING` stage fetches `CODING` and `REQUIREMENTS` outputs instead of dumping all previous outputs).

---

### 4. Progressive Skill Disclosure (`SkillToolset`) & Gemini Context Caching
#### [MODIFY] [executor.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/workflow/executor.py) & [adk_runner.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/workflow/adk_runner.py)
- **SkillToolset Integration**: Bind task-scoped `SkillToolset` to agents so full skill instructions are loaded dynamically via `load_skill` tool calls.
- **Gemini Context Caching**: Configure `CachedContent` API for base prompt system instructions and skill toolsets. Extract `usage_metadata.cached_content_token_count` and accumulate `cached_tokens` per task.

---

### 5. Parallel Tool & DAG Task Execution
#### [MODIFY] [adk_runner.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/workflow/adk_runner.py)
- **Concurrent Function Call Dispatcher**: Execute Gemini's native parallel function calls concurrently in Python worker threads.
- **Thread-Safe Event Queue**: Push thoughts, tool call starts, skill loads, tool results, and status updates into a thread-safe event queue.
#### [MODIFY] [coordinator.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/agents/coordinator.py)
- **`execute_sprint_dag()`**: Multithreaded execution using `ThreadPoolExecutor`:
  - Run all tasks with satisfied dependencies concurrently (`IN_PROGRESS`).
  - Set unfulfilled dependent tasks to `WAITING_DEPENDENCY`.
  - As parent tasks hit `COMPLETED`, unblock dependent tasks and launch them in parallel worker threads.

---

### 6. Real-Time Streamlit UI & Telemetry
#### [MODIFY] [streamlit_app.py](file:///c:/projects/GenAI_Repo/sdlc-skills-multi-agent-system/ui/streamlit_app.py)
- **Live Status Board**: Render a real-time DAG task grid showing state badges (`IN_PROGRESS` 🟡, `WAITING_DEPENDENCY` ⏳, `COMPLETED` ✅, `REJECTED` ❌).
- **Live Event Streamer**: Display streaming thoughts, tool calls, and skill activations dynamically in `st.status` expanders.
- **Token Savings Dashboard**: Display total tokens saved via Gemini Context Caching.

---

## Verification Plan

### Automated Tests
- `pytest tests/test_parallel_dag.py`: Test concurrent task execution and dependency waiting.
- `pytest tests/test_parallel_tools.py`: Test concurrent dispatch of parallel function calls.
- `pytest tests/test_stage_memory.py`: Verify stage-targeted memory retrieval for testing/coding tasks.
- `pytest tests/test_feedback.py`: Verify rejection feedback persistence and vector memory indexing.
- `pytest tests/test_executor.py`: Verify `SkillToolset` progressive disclosure and token usage capturing.

### Manual Verification
- Run Streamlit app (`streamlit run ui/streamlit_app.py`).
- Initiate a multi-agent sprint and verify real-time status board, live streaming of thoughts/tools, context caching token savings badge, and feedback handling on tool rejection.
