import sys
import os
import queue
import threading
import time
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import streamlit as st
try:
    from streamlit.runtime.scriptrunner import add_script_run_ctx
except ImportError:  # pragma: no cover - compatibility with older Streamlit
    add_script_run_ctx = None

# Set page config — MUST be the very first Streamlit command
st.set_page_config(
    page_title="SDLC Multi Skill Agent System",
    page_icon="🤖",
    layout="wide"
)

import json
from datetime import datetime
from agents.coordinator import Coordinator
from session import active_session
from session.models import Sprint, Task, ApprovalRequest
from skills.registry import ALL_SKILLS


def drain_live_events(event_queue, status_box):
    """Render queued coordinator events from the Streamlit script thread."""
    drained = 0
    while True:
        try:
            event_type, payload = event_queue.get_nowait()
        except queue.Empty:
            break
        drained += 1
        if event_type == "TEXT":
            status_box.write(f"💬 {payload[:150]}...")
        elif event_type == "TOOL_CALL":
            status_box.write(
                f"🔧 **Tool Called:** `{payload.get('name')}` | "
                f"Args: `{payload.get('args')}`"
            )
        elif event_type == "STATUS_CHANGE":
            status_box.write(
                f"🔄 **Task Status:** `{payload.get('title')}` ➔ "
                f"`{payload.get('status')}`"
            )
    return drained


def render_task_board(container, session_manager, sprint_id, interactive: bool = False):
    """Render the task board from fresh database state into a container."""
    db = session_manager.get_db()
    db.expire_all()
    tasks = db.query(Task).filter(Task.sprint_id == sprint_id).all()

    with container.container():
        col_waiting, col_pending, col_progress, col_done = st.columns(4)

        with col_waiting:
            st.markdown("#### ⏳ WAITING DEP")
            for item in [t for t in tasks if t.status == "WAITING_DEPENDENCY"]:
                st.markdown(
                    f"""
                    <div style='background: rgba(255, 159, 67, 0.1); border-left: 5px solid #ff9f43; border-radius: 8px; padding: 10px; margin-bottom: 10px;'>
                        <b>{item.title}</b><br/>
                        <span class='badge badge-pending'>{item.agent}</span>
                        <p style='font-size:0.8rem; margin-top:5px;'>Deps: {item.depends_on or 'None'}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with col_pending:
            st.markdown("#### 📋 PENDING")
            for item in [t for t in tasks if t.status == "PENDING"]:
                st.markdown(
                    f"""
                    <div style='background: rgba(255, 217, 61, 0.1); border-left: 5px solid #FFD93D; border-radius: 8px; padding: 10px; margin-bottom: 10px;'>
                        <b>{item.title}</b><br/>
                        <span class='badge badge-pending'>{item.agent}</span>
                        <p style='font-size:0.9rem; margin-top:5px;'>Stage: `{item.stage or 'CODING'}`</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with col_progress:
            st.markdown("#### ⚙️ IN PROGRESS")
            for item in [t for t in tasks if t.status == "IN_PROGRESS"]:
                st.markdown(
                    f"""
                    <div style='background: rgba(108, 92, 231, 0.1); border-left: 5px solid #6C5CE7; border-radius: 8px; padding: 10px; margin-bottom: 10px;'>
                        <b>{item.title}</b><br/>
                        <span class='badge badge-progress'>{item.agent}</span>
                        <p style='font-size:0.9rem; margin-top:5px;'>{item.description or ''}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        with col_done:
            st.markdown("#### ✅ COMPLETED")
            for item in [t for t in tasks if t.status == "COMPLETED"]:
                if interactive:
                    with st.expander(f"✔️ {item.title}"):
                        st.caption(
                            f"Agent: `{item.agent}` | Stage: `{item.stage}` | "
                            f"Cached Tokens: `{item.cached_tokens or 0}`"
                        )
                        st.text_area(
                            "Result Output",
                            value=item.output or "No output logged.",
                            height=150,
                            key=f"out_{item.id}",
                        )
                else:
                    st.markdown(
                        f"""
                        <div style='background: rgba(107, 203, 119, 0.1); border-left: 5px solid #6BCB77; border-radius: 8px; padding: 10px; margin-bottom: 10px;'>
                            <b>✔️ {item.title}</b><br/>
                            <span class='badge badge-completed'>{item.agent}</span>
                            <p style='font-size:0.8rem;'>Stage: `{item.stage}` | Cached Tokens: `{item.cached_tokens or 0}`</p>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

        failed_items = [t for t in tasks if t.status in ("FAILED", "REJECTED")]
        if failed_items:
            st.markdown("#### ❌ FAILED / REJECTED")
            for item in failed_items:
                if interactive:
                    with st.expander(f"{item.status} • {item.title}"):
                        st.caption(f"Agent: `{item.agent}` | Stage: `{item.stage}`")
                        st.text_area(
                            "Result Output",
                            value=item.output or "No output logged.",
                            height=150,
                            key=f"err_out_{item.id}",
                        )
                else:
                    st.markdown(
                        f"<div style='background: rgba(214, 48, 49, 0.1); border-left: 5px solid #d63031; border-radius: 8px; padding: 10px; margin-bottom: 10px;'><b>{item.title}</b><br/><span class='badge badge-progress'>{item.status}</span><p style='font-size:0.8rem;'>{item.output or ''}</p></div>",
                        unsafe_allow_html=True,
                    )


def run_with_live_updates(coordinator, session_manager, sprint_id, execute):
    """Run coordinator work in the background and render updates on the main thread."""
    event_queue = queue.Queue()
    result = {}
    status_box = st.status("⚡ Agent Execution Stream...", expanded=True)

    def event_sink(event_type, payload):
        event_queue.put((event_type, payload))

    def worker():
        try:
            result["reply"] = execute(event_callback=event_sink)
        except BaseException as exc:  # surface worker failures in the UI
            result["error"] = exc
        finally:
            result["done"] = True

    thread = threading.Thread(target=worker, name="sprint-coordinator", daemon=True)
    if add_script_run_ctx is not None:
        add_script_run_ctx(thread)
    thread.start()

    live_board = st.empty()
    while not result.get("done") or not event_queue.empty():
        drain_live_events(event_queue, status_box)
        render_task_board(live_board, session_manager, sprint_id, interactive=False)
        time.sleep(0.3)

    drain_live_events(event_queue, status_box)
    render_task_board(live_board, session_manager, sprint_id, interactive=False)
    thread.join()

    if "error" in result:
        status_box.update(label="❌ Execution failed", state="error", expanded=True)
        raise result["error"]

    status_box.update(label="✅ Execution Completed!", state="complete", expanded=False)
    return result.get("reply", "")

# Initialize coordinator
if "coordinator" not in st.session_state:
    # Check if reset was requested
    skip_restore = st.session_state.get("skip_restore", False)
    st.session_state.coordinator = Coordinator(skip_restore=skip_restore)
    # Clear the skip_restore flag after use
    if "skip_restore" in st.session_state:
        del st.session_state.skip_restore

coordinator = st.session_state.coordinator
session_manager = coordinator.session_manager
memory_manager = coordinator.memory_manager

# Premium custom styling using CSS injections
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700&display=swap');
    
    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
    }
    
    /* Header styling */
    .title-gradient {
        background: linear-gradient(135deg, #FF6B6B 0%, #4D96FF 50%, #6BCB77 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-weight: 700;
        font-size: 2.8rem;
        margin-bottom: 0.5rem;
    }
    .subtitle {
        color: #8E98A8;
        font-size: 1.1rem;
        margin-bottom: 2rem;
    }
    
    /* Card design */
    .card-glass {
        background: rgba(255, 255, 255, 0.05);
        border-radius: 12px;
        border: 1px solid rgba(255, 255, 255, 0.1);
        padding: 1.2rem;
        margin-bottom: 1rem;
        box-shadow: 0 4px 15px rgba(0, 0, 0, 0.1);
        backdrop-filter: blur(10px);
    }
    
    /* Badge styling */
    .badge {
        padding: 0.2rem 0.5rem;
        border-radius: 6px;
        font-size: 0.8rem;
        font-weight: 600;
        text-transform: uppercase;
        display: inline-block;
        margin-right: 0.5rem;
    }
    .badge-pending { background: #FFD93D; color: #1e1e1e; }
    .badge-progress { background: #6C5CE7; color: #ffffff; }
    .badge-completed { background: #6BCB77; color: #ffffff; }
    
    /* Tasks board styling */
    .kanban-col {
        background: rgba(0,0,0,0.15);
        border-radius: 16px;
        padding: 1rem;
        min-height: 400px;
    }
    </style>
    """,
    unsafe_allow_html=True
)

st.markdown("<h1 class='title-gradient'>SDLC Multi Skill Agent System</h1>", unsafe_allow_html=True)
st.markdown("<p class='subtitle'>Multi-Agent SDLC Orchestrator with Skill-First Architecture</p>", unsafe_allow_html=True)

# -----------------
# Sidebar Operations
# -----------------
db = session_manager.get_db()
sprints = db.query(Sprint).order_by(Sprint.created_at.desc()).all()

with st.sidebar:
    st.markdown("### 🗂️ Session & Sprints")
    sprint_opts = {f"Sprint #{s.id} - {s.requirement[:30]}...": s.id for s in sprints}
    
    if st.button("➕ Reset/New Session"):
        active_session.active_sprint_id = None
        # Set flag to skip sprint restoration on re-initialization
        st.session_state.skip_restore = True
        # Remove coordinator from session state to force re-initialization
        if "coordinator" in st.session_state:
            del st.session_state.coordinator
        # Clear any cached widget state for the sprint selector
        if "sprint_selector" in st.session_state:
            del st.session_state.sprint_selector
        st.rerun()
    
    # Add "None" option to allow deselecting
    sprint_opts_with_none = {"-- No Active Sprint --": None, **sprint_opts}
    
    # Determine default index: if a reset just happened (skip_restore flag was
    # consumed during this run), default to "-- No Active Sprint --" (index 0).
    # Otherwise, try to match the currently active sprint.
    default_index = 0
    if active_session.active_sprint_id is not None:
        sprint_names = list(sprint_opts_with_none.keys())
        for idx, name in enumerate(sprint_names):
            if sprint_opts_with_none[name] == active_session.active_sprint_id:
                default_index = idx
                break
    
    selected_sprint_name = st.selectbox(
        "Select Active Sprint:",
        options=list(sprint_opts_with_none.keys()),
        index=default_index,
        key="sprint_selector"
    )
    selected_sprint_id = sprint_opts_with_none[selected_sprint_name]
    # Set active session based on selector
    active_session.active_sprint_id = selected_sprint_id

    # Telemetry Traces
    st.markdown("---")
    st.markdown("### 📊 System Telemetry Traces")
    if active_session.active_sprint_id:
        tasks = db.query(Task).filter(Task.sprint_id == selected_sprint_id).all()
        # Compile real telemetry stats from persisted per-task results.
        completed_tasks = [t for t in tasks if t.status == 'COMPLETED']
        total_tokens = sum(t.total_tokens or 0 for t in completed_tasks)
        input_tokens = sum(t.input_tokens or 0 for t in completed_tasks)
        thoughts_tokens = sum(t.thoughts_tokens or 0 for t in completed_tasks)
        output_tokens = sum(t.output_tokens or 0 for t in completed_tasks)
        cached_tokens = sum(t.cached_tokens or 0 for t in completed_tasks)
        latencies = [t.latency_seconds or 0 for t in completed_tasks]
        avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
        
        st.markdown(f"**Loaded Skills Count:** `{len(active_session.session_manager.load_sprint_state(selected_sprint_id).loaded_skills) if selected_sprint_id else 0}`")
        st.markdown(f"**Completed Steps:** `{len(completed_tasks)} / {len(tasks)}`")
        st.markdown(f"**Total Tokens Used:** `{total_tokens}`")
        st.markdown(f"**💡 Tokens Saved via Caching:** `{cached_tokens}`")
        st.markdown(f"**↳ Input / Thoughts / Output:** `{input_tokens} / {thoughts_tokens} / {output_tokens}`")
        st.markdown(f"**Average Latency:** `{avg_latency:.2f}s / step`")
        
        # Telemetry detail logs
        if completed_tasks:
            st.markdown("**Logs:**")
            for ct in completed_tasks:
                st.caption(
                    f"🤖 `{ct.agent}` | Skills: `{ct.skills_needed}` | "
                    f"Tokens: `{ct.total_tokens or 0}` (Cached: {ct.cached_tokens or 0}) | "
                    f"Latency: `{(ct.latency_seconds or 0):.2f}s`"
                )
    else:
        st.caption("Initiate a sprint to display execution telemetry.")

# -----------------
# Main View Areas
# -----------------
if not active_session.active_sprint_id:
    # Landing / Prompting page
    st.markdown(
        """
        <div class='card-glass'>
            <h3>👋 Welcome to SDLC Skills Multi Agent System</h3>
            <p>This workspace implements an advanced software development multi-agent orchestrator. 
            Instead of prompting agents with large, redundant coding guidelines, this system loads domain knowledge (e.g. Java standards, API design, Logging models) dynamically <b>only when needed</b>.</p>
            <p><b>To begin, type your system requirements in the chat input below.</b></p>
            <p>Example: <i>"Build a Java Spring Boot REST API for a secure library management system with structured log statements and unit tests."</i></p>
        </div>
        """,
        unsafe_allow_html=True
    )
else:
    # Load Sprint State
    sprint_id = active_session.active_sprint_id
    state = session_manager.load_sprint_state(sprint_id)
    
    # 1. Human Approvals Panel (Safety Critical Operations)
    pending_approvals = session_manager.get_pending_approvals(sprint_id)
    if pending_approvals:
        st.markdown("### ⚠️ Action Required: Pending Approvals")
        for req in pending_approvals:
            args_parsed = json.loads(req.arguments)
            with st.container(border=True):
                st.write(f"**Tool:** `{req.tool_name}`")
                
                # Format arguments nicely
                if "content" in args_parsed:
                    # File write content
                    file_path = args_parsed.get("path", "")
                    full_content = args_parsed["content"]
                    is_markdown = file_path.lower().endswith((".md", ".markdown"))
                    preview_lang = "markdown" if is_markdown else "java"
                    st.code(
                        full_content[:300] + ("..." if len(full_content) > 300 else ""),
                        language=preview_lang,
                    )
                    st.caption(f"Path: `{file_path}`")
                    # Full-content viewer so the whole generated file (e.g. a design
                    # agent's .md) can be read before approving/rejecting.
                    if len(full_content) > 300:
                        with st.expander("📄 View full content"):
                            if is_markdown:
                                view_mode = st.radio(
                                    "View mode",
                                    ["Rendered", "Raw"],
                                    horizontal=True,
                                    key=f"view_mode_{req.id}",
                                )
                                if view_mode == "Rendered":
                                    st.markdown(full_content)
                                else:
                                    st.code(full_content, language="markdown")
                            else:
                                st.code(full_content, language=preview_lang)
                elif "command" in args_parsed:
                    # Shell command
                    st.code(args_parsed["command"], language="bash")
                else:
                    st.json(args_parsed)
                
                col_app, col_rej = st.columns(2)
                with col_app:
                    if st.button(f"✅ Approve #{req.id}", key=f"app_{req.id}"):
                        with st.spinner("Executing approved tool action..."):
                            res = coordinator.approve_and_execute(req.id)
                            st.success(res)
                            st.rerun()
                with col_rej:
                    feedback_input = st.text_input("Feedback if rejecting:", key=f"feed_text_{req.id}")
                    if st.button(f"❌ Reject #{req.id}", key=f"rej_{req.id}"):
                        coordinator.reject_action(req.id, feedback_input)
                        st.warning("Action rejected.")
                        st.rerun()

    # Main Tabs
    tab_board, tab_memory, tab_skills = st.tabs(["📋 DAG Sprint Board", "🧠 Memory & Decisions", "🛠️ Skills Library"])

    with tab_board:
        # Action Buttons
        col_exec, col_full, col_stat = st.columns([2, 2, 6])
        with col_exec:
            if st.button("⚡ Execute Ready DAG Tasks (Parallel)"):
                reply = run_with_live_updates(
                    coordinator,
                    session_manager,
                    sprint_id,
                    coordinator.execute_next_pending_task,
                )
                st.info(reply)
                st.rerun()
        with col_full:
            if st.button("🚀 Run Full Sprint DAG"):
                reply = run_with_live_updates(
                    coordinator,
                    session_manager,
                    sprint_id,
                    coordinator.execute_sprint_dag,
                )
                st.info(reply)
                st.rerun()
        
        render_task_board(st.container(), session_manager, sprint_id, interactive=True)
                    
    with tab_memory:
        st.markdown("### 🧠 Long-Term memory & Decisions")
        memories = session_manager.get_memories(sprint_id)
        
        # Display decisions, summaries, and feedback
        long_term_mems = [m for m in memories if m.type in ('summary', 'decision', 'feedback')]
        if not long_term_mems:
            st.info("No long-term memory records yet.")
        else:
            for m in long_term_mems:
                icon = "💡" if m.type == 'decision' else "📝" if m.type == 'summary' else "👤"
                st.markdown(f"**{icon} [{m.type.upper()}]** ({m.created_at.strftime('%H:%M:%S')})")
                st.markdown(m.content)
                st.markdown("---")

    with tab_skills:
        st.markdown("### 🛠️ Skills Library")
        st.write("Dynamic loaded skills for this sprint: " + ", ".join([f"`{sk}`" for sk in state.loaded_skills]))
        
        for sk_key, sk_instance in ALL_SKILLS.items():
            loaded_status = "🟢 ACTIVE IN RUNTIME" if sk_key in state.loaded_skills else "⚪ AVAILABLE"
            with st.expander(f"{sk_instance.name} - {loaded_status}"):
                st.write(f"**Description:** {sk_instance.description}")
                st.markdown("**Instructions injected into prompt:**")
                st.code(sk_instance.instructions, language="markdown")

# -----------------
# Chat Window
# -----------------
st.markdown("---")
st.markdown("### 💬 Orchestration Chat Log")

# Display historical messages in current sprint
if active_session.active_sprint_id:
    history = session_manager.get_memories(active_session.active_sprint_id, type='short-term')
    for msg in history:
        with st.chat_message(msg.role):
            st.write(msg.content)

# Chat Input
user_input = st.chat_input("Input your requirements, ask questions, or issue commands ('run next', 'status')...")

if user_input:
    # Show user message immediately
    with st.chat_message("user"):
        st.write(user_input)
        
    with st.chat_message("assistant"):
        with st.spinner("Coordinator routing request..."):
            response = coordinator.chat(user_input)
            st.write(response)
            st.rerun()
