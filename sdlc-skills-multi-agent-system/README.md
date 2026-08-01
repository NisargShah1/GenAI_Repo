# SDLC Skills Multi-Agent System 🤖

A multi-agent system that runs an entire **Software Development Life Cycle (SDLC)** sprint — from requirement analysis to design, coding, testing, review, and documentation — using specialized [Google ADK](https://github.com/google/adk-python) agents backed by Gemini.

The core idea is **skills**: instead of stuffing every domain standard (Java, Spring, security, testing, …) into one giant prompt, each agent loads **only the skills the current task needs**. This keeps prompts small, cuts token usage, and lowers latency — while still enforcing the right standards for each task.

It offers two interfaces:
1. **Command Line Interface (`app.py`)**: A conversational CLI to drive a sprint from the terminal.
2. **Streamlit Dashboard (`ui/streamlit_app.py`)**: A visual dashboard to plan sprints, run the task DAG in parallel with a live status board and streaming agent thoughts/tool calls, review token/latency telemetry, and approve tool actions (human-in-the-loop).

---

## 🎯 Why Skills? (Prompt Size, Tokens & Latency)

Traditional agents ship a single, ever-growing system prompt that describes *every* rule the model might need. That prompt is re-sent on every call — you pay for those input tokens on **every** turn, and larger prompts mean higher latency.

This system takes a **skills-based, just-in-time** approach:

- **Small base prompts.** Each agent role (`requirement_agent`, `design_agent`, `coding_agent`, `testing_agent`, `review_agent`, `documentation_agent`) has a base prompt kept intentionally short (~under 150 words). See `BASE_PROMPTS` in [`workflow/executor.py`](workflow/executor.py).
- **Skills are modular and loaded on demand.** Each skill (e.g. `java-skill`, `spring-skill`, `security-skill`) is a self-contained [`google.adk.skills.Skill`](skills/) with its own `instructions`. The full catalog lives in [`skills/registry.py`](skills/registry.py).
- **Skills are exposed as tools, not injected into the prompt.** During planning, the Coordinator assigns each task the exact `skills_needed`; keyword detection ([`skills/loader.py`](skills/loader.py)) maps requirement text to skills. At execution time the Executor wraps **only those skills** in a [`SkillToolset`](https://google.github.io/adk-docs/skills/) and hands it to the agent alongside the regular tools. The agent then uses ADK **progressive disclosure**: only the lightweight L1 metadata (skill name + description) rides on every call, and the full L2 `instructions` are pulled in on demand via the auto-generated `load_skill` tool when the agent decides a skill is relevant.

```
Every call  =  short base role prompt  +  skill L1 metadata (name + description)
On demand   =  agent calls load_skill(...) to pull a skill's full instructions
            (not: base prompt + full text of every needed skill, every time)
```

**The result:**
- 🔽 **Smaller prompts** — a coding task loads `java-skill` + `spring-skill`, not documentation/security/git standards it will never use.
- 🪙 **Fewer input tokens per call** — you don't repeatedly pay for irrelevant standards.
- ⚡ **Lower latency** — smaller inputs return faster.
- 🎯 **Higher precision** — the model isn't distracted by rules unrelated to the task.

### Built-in telemetry

Every task execution records **real Gemini token usage** (input, thoughts, output, total) and **wall-clock latency** so you can measure the savings directly. Metrics are persisted per-task in the database and logged, e.g.:

```
[TELEMETRY] Agent: coding_agent | Skill size: 2 | Prompt size: 118 words |
Input tokens: 1423 | Thoughts tokens: 210 | Output tokens: 980 |
Total tokens: 2613 | Latency: 7.42s
```

See `execute_task` in [`workflow/executor.py`](workflow/executor.py) and `TokenUsage` in [`workflow/adk_runner.py`](workflow/adk_runner.py). The Streamlit dashboard surfaces these numbers per task.

---

## 🕸️ Parallel DAG Execution (SDLC lifecycle aware)

A sprint is not a flat list — it is a **DAG** whose edges come from two places:

1. **Explicit task dependencies.** The Planner emits `depends_on` (parent task titles) for each task; task IDs and case/whitespace variations of titles are matched tolerantly.
2. **Standard SDLC lifecycle stages.** Every task carries a `stage`, defaulted from its agent when the plan omits one. The canonical order lives in [`workflow/stages.py`](workflow/stages.py):

```
REQUIREMENTS → DESIGN → CODING → TESTING → REVIEW → DOCUMENTATION
```

A task becomes **ready** only when *both* its explicit parents **and every task in each prerequisite stage** are `COMPLETED`. Tasks inside the same stage have no implicit ordering, so they run **concurrently**.

```
REQUIREMENTS ──▶ DESIGN ──▶ CODING ──▶ TESTING ──▶ REVIEW ──▶ DOCUMENTATION
   (task A)      (task B)   (task D)
   (task A2)     (task C)   (task E)   ← A/A2, B/C and D/E each run in parallel
```

- `Coordinator.execute_next_pending_task()` runs one **wave** of ready tasks in a `ThreadPoolExecutor` (`run next` in the CLI, *Execute Ready DAG Tasks* in the dashboard).
- `Coordinator.execute_sprint_dag()` runs the **whole sprint**: it keeps a worker pool busy, and as each task completes it re-resolves the DAG and immediately launches whatever that unblocked (*Run Full Sprint DAG*).
- Task status moves through `PENDING → WAITING_DEPENDENCY → IN_PROGRESS → COMPLETED` (or `FAILED`), streamed live to the dashboard board.
- **Failures are isolated:** a failing task is marked `FAILED`, its siblings keep running, and its dependents stay `WAITING_DEPENDENCY`. Unknown dependency titles or cycles stop the run with an explicit message instead of hanging.
- Each worker thread uses its own thread-local database session, so parallel tasks never share a SQLAlchemy `Session`.

**Why it matters:** independent work (e.g. two design documents, or coding plus its API spec) no longer waits in line. Wall-clock sprint time drops roughly to the length of the critical path through the stages rather than the sum of every task, while the lifecycle rules still guarantee no agent codes before the design exists or tests before the code exists.

---

## 🧠 Gemini Context Caching (token cost & latency)

As a sprint progresses, each task's prompt carries a growing prefix: the role instruction, the tool declarations, and the accumulated context from earlier stages. That prefix is **identical across turns** — and without caching you pay full input-token price for it every single call.

This system enables **ADK-native Gemini context caching** ([`workflow/adk_runner.py`](workflow/adk_runner.py)): each agent is wrapped in an ADK `App` configured with a `ContextCacheConfig`, and `ADKRunnerManager` keeps **one ADK session per sprint**, so successive turns build on the same cached prefix.

```
Without caching:  full prompt prefix re-sent and re-billed on every turn
With caching:     prefix uploaded once → later turns reference the cache
                  and send only the new task prompt
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `min_tokens` | `2048` | Gemini 2.5's minimum cacheable prefix; shorter prompts stay uncached |
| `ttl_seconds` | `1800` | The cache lives 30 minutes — long enough for a sprint |
| `cache_intervals` | `10` | How many turns may reuse a cache before it is refreshed |
| `ENABLE_CONTEXT_CACHE` | `true` | Set to `false` to disable caching entirely |

**The effect:**
- 🪙 **Lower token cost** — cached input tokens are billed at a fraction of normal input tokens, and the repeated prefix is the largest part of a late-stage prompt.
- ⚡ **Lower latency** — the model does not re-process the cached prefix on every call.
- 📊 **Measured, not assumed** — cached tokens are read from Gemini's `usage_metadata.cached_content_token_count`, accumulated into each task's `cached_tokens`, and shown in the dashboard as **💡 Tokens Saved via Caching**.

> Caching complements skills rather than replacing them: skills keep the prefix small in the first place, caching stops you from paying for it repeatedly. Reuse applies to turns sharing the same instruction/tool configuration, so a change of agent role starts a fresh cache prefix.

---

## 🚀 Features

- **Coordinator / Planner / Executor pipeline:** The [`Coordinator`](agents/coordinator.py) turns a plain-English requirement into a structured **sprint plan** (`Planner`), then runs it as a **parallel DAG** (`Executor`), passing each task the outputs of its prerequisite stages as context.
- **Lifecycle-aware parallelism:** Tasks respect both explicit `depends_on` edges and the standard SDLC stage order, so same-stage work runs concurrently and downstream stages wait.
- **Gemini context caching:** The repeated prompt prefix is cached across a sprint's turns to cut input-token cost and latency, with the savings reported per task.
- **Six specialist agents:** Requirement (BA), Design (Architect), Coding (Senior Dev), Testing (QA), Review (Principal Reviewer), and Documentation (Tech Writer).
- **10 pluggable skills:** `java`, `spring`, `api`, `logging`, `testing`, `security`, `git`, `documentation`, `review`, `architecture` — loaded dynamically per task.
- **Model tiering:** Reasoning-heavy roles (coding, design, planning) use `gemini-2.5-pro`; the rest use `gemini-2.5-flash` for speed and cost.
- **Real tools:** filesystem, git, code search, shell, and Jira tools ([`tools/`](tools/)) that agents can call to actually read/write code and run commands.
- **Human-in-the-loop approvals:** Side-effecting tool calls require explicit approval before running ([`tools/approval.py`](tools/approval.py)), reviewed from the dashboard. By default only `write_file` is gated — set `APPROVAL_REQUIRED_TOOLS` to gate more (e.g. `write_file,delete_file,execute_command`). Rejection feedback is stored in memory and returned to the agent.
- **Persistent memory:** Short-term chat, long-term decisions/feedback, automatic summarization + pruning, and lightweight semantic recall ([`memory/`](memory/)).
- **Durable sessions:** Sprints, tasks, memory, and ADK session IDs are persisted (SQLite by default) so work survives restarts.

## 🛠️ Tech Stack

- **Language:** Python 3.10+
- **Agent Framework:** Google ADK (`google-adk`)
- **LLM:** Gemini 2.5 Pro / Flash via **Vertex AI** (or Gemini API key fallback)
- **UI:** Streamlit
- **Persistence:** SQLAlchemy + SQLite (`skillforge.db`)
- **Testing:** pytest

## 🧭 Architecture

```
User requirement
      │
      ▼
┌─────────────┐     generates      ┌──────────────┐
│ Coordinator │ ─────────────────▶ │ Sprint Plan  │  (task DAG, each:
│  (chat/CLI) │                    │  (Planner)   │   agent + stage + skills)
└─────────────┘                    └──────┬───────┘
      │  run next / run DAG                │
      ▼                                    ▼
┌─────────────┐   base prompt +     ┌──────────────┐   tools    ┌──────────────────┐
│  Executor   │   SkillToolset ───▶ │  ADK Agent   │ ─────────▶ │  Tools           │
│             │   (needed skills)   │  (Gemini)    │            │ fs/git/… + skills│
└──────┬──────┘                     └──────┬───────┘            └────┬─────────────┘
       │ token + latency telemetry         │ output                  │ approval
       ▼                                    ▼                         ▼
   Database  ◀──── memory / decisions ──── Memory Manager      Human-in-the-loop
```

## 📸 Screenshots

| | |
| --- | --- |
| ![Requirement agent](docs/1%20-%20Requirement-agent.jpg) | ![Design agent (human-in-loop)](docs/2%20-%20design-agent-with-human-in-loop.jpg) |
| ![Coding agent](docs/3%20-%20coding-agent-code-generator.jpg) | ![Skill library](docs/skill-library.jpg) |
| ![Sprint tasks progress](docs/sprint-tasks-progress.jpg) | ![Agent workflow chat](docs/agent-workflow-chat.jpg) |
| ![context caching](docs/context-caching.jpg) | ![sprint task run progress](docs/sprint-task-run-progress.jpg) |
---

## 📦 End-to-End Setup Guide

### 1. Prerequisites

- **Python 3.10 or higher** installed.
- Access to **Gemini**, via either:
  - **Vertex AI (default):** a Google Cloud project with the *Vertex AI API* enabled and a **service-account key JSON** with Vertex AI access, **or**
  - **Gemini API key (fallback):** a key from [Google AI Studio](https://aistudio.google.com/).

### 2. Clone the Repository

```bash
git clone https://github.com/NisargShah1/GenAI_Repo.git
cd GenAI_Repo/sdlc-skills-multi-agent-system
```

### 3. Create a Virtual Environment (Recommended)

**Mac/Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

**Windows:**
```bash
python -m venv venv
venv\Scripts\activate
```

### 4. Install Dependencies

> Note: the requirements file is named `requirement.txt` (singular).

```bash
pip install -r requirement.txt
```

### 5. Configure Environment Variables

Copy the example file and fill in your values:

```bash
cp .env.example .env
```

**Option A — Vertex AI (default):**
```dotenv
GOOGLE_GENAI_USE_VERTEXAI=true
GOOGLE_CLOUD_PROJECT=your_gcp_project_id
GOOGLE_CLOUD_LOCATION=us-central1
GOOGLE_APPLICATION_CREDENTIALS=/absolute/path/to/service-account-key.json
DATABASE_URL=sqlite:///skillforge.db

# Optional
ENABLE_CONTEXT_CACHE=true          # Gemini context caching (default: true)
APPROVAL_REQUIRED_TOOLS=write_file # Tools gated by human approval
```

**Option B — Gemini API key (fallback):**
```dotenv
GOOGLE_GENAI_USE_VERTEXAI=false
GEMINI_API_KEY=your_gemini_api_key_here
DATABASE_URL=sqlite:///skillforge.db
```

> `.env` and `*.db` are git-ignored — never commit your credentials.

### 6. Run the Application

**Streamlit dashboard (recommended):**
```bash
streamlit run ui/streamlit_app.py
```
Then open the URL Streamlit prints (usually `http://localhost:8501`).

**Command Line Interface:**
```bash
python app.py
```

### 7. Use It

1. Enter a plain-English requirement (e.g. *"Build a Spring Boot REST API for user management with JWT security and JUnit tests"*).
2. The Coordinator generates a **sprint plan** — a DAG of tasks, each with an assigned agent, SDLC stage, dependencies, and the skills it will load.
3. Send **`run next`** (CLI) or click **Execute Ready DAG Tasks** to run the next wave in parallel, or **Run Full Sprint DAG** to execute the whole sprint end to end while the board streams status changes, agent thoughts, and tool calls.
4. Approve any pending file writes from the dashboard.
5. Watch per-task **token usage, cached tokens, and latency** to see the effect of skill-scoped prompts and context caching.

CLI commands: `run next` · `status` · `reset` · `exit`

### 8. Run the Tests

```bash
pytest
```

---

## 📂 Project Structure

```
sdlc-skills-multi-agent-system/
├── app.py                  # CLI entry point
├── config.py               # Model + Vertex AI / API-key configuration
├── agents/coordinator.py   # Orchestrates planning + execution
├── workflow/
│   ├── planner.py          # Requirement → structured SprintPlan
│   ├── executor.py         # Base prompts + skill injection + telemetry
│   ├── stages.py           # Canonical SDLC stage order + prerequisites
│   └── adk_runner.py       # ADK Runner/App + context caching + token capture
├── skills/                 # 10 modular skills + registry + keyword loader
├── tools/                  # filesystem, git, search, shell, jira, approval
├── memory/                 # short/long-term + summarization + vector recall
├── session/               # SQLAlchemy models + session/state management
├── ui/streamlit_app.py     # Streamlit dashboard
├── tests/                  # pytest suite
└── requirement.txt         # Python dependencies
```
