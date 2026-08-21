import os
import re
import html
import json
import time
import requests
import streamlit as st
from pathlib import Path
import config
from agent.runner import AgentRunner, AgentEvent
from agent.adk_agent import get_tool_metadata
from knowledge_graph import Neo4jUnavailableError, get_store, ingest_folder, reset_store
from knowledge_graph.retrieval import build_context_prompt, retrieve_context

# Page configuration
st.set_page_config(
    page_title="Dev Throng AI (Qwen 3.5)",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for styling
st.markdown("""
<style>
    /* Main container styling */
    .main-header {
        font-size: 2.2rem;
        font-weight: 700;
        background: linear-gradient(135deg, #4285F4 0%, #34A853 50%, #FBBC05 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-bottom: 0.2rem;
    }
    .sub-header {
        color: #888888;
        font-size: 1rem;
        margin-bottom: 1.5rem;
    }
    .status-badge-ok {
        background-color: rgba(52, 168, 83, 0.15);
        color: #34A853;
        padding: 4px 10px;
        border-radius: 12px;
        font-weight: 600;
        font-size: 0.85rem;
        display: inline-block;
    }
    .status-badge-err {
        background-color: rgba(234, 67, 53, 0.15);
        color: #EA4335;
        padding: 4px 10px;
        border-radius: 12px;
        font-weight: 600;
        font-size: 0.85rem;
        display: inline-block;
    }
    .tool-box {
        background: rgba(255, 255, 255, 0.05);
        border: 1px solid rgba(255, 255, 255, 0.1);
        border-radius: 8px;
        padding: 10px;
        margin: 5px 0;
        font-family: monospace;
        font-size: 0.85rem;
    }
</style>
""", unsafe_allow_html=True)

def check_ollama_status(url: str):
    """Pings Ollama server to get health and model list."""
    try:
        res = requests.get(f"{url}/api/tags", timeout=2)
        if res.status_code == 200:
            data = res.json()
            models = [m.get("name") for m in data.get("models", [])]
            return True, models
        return False, []
    except Exception:
        return False, []

def apply_neo4j_settings(
    uri: str,
    user: str,
    password: str,
    database: str,
    trust_all_certificates: bool = False,
):
    """Point the shared Neo4j store at the settings entered in the sidebar."""
    changed = (
        config.NEO4J_URI != uri
        or config.NEO4J_USER != user
        or config.NEO4J_PASSWORD != password
        or config.NEO4J_DATABASE != database
        or config.NEO4J_TRUST_ALL_CERTIFICATES != trust_all_certificates
    )
    config.NEO4J_URI = uri
    config.NEO4J_USER = user
    config.NEO4J_PASSWORD = password
    config.NEO4J_DATABASE = database
    config.NEO4J_TRUST_ALL_CERTIFICATES = trust_all_certificates
    if changed:
        reset_store()


def render_kg_retrieval(payload):
    """Show which files, paths, and excerpts the graph returned for a question."""
    if not payload:
        return

    if payload.get("error"):
        st.warning(f"🕸️ Knowledge graph unavailable: {payload['error']}")
        return

    chunks = payload.get("chunks", [])
    if not chunks:
        return

    files = []
    for chunk in chunks:
        if chunk["file_path"] not in files:
            files.append(chunk["file_path"])

    label = (
        f"🕸️ Knowledge Graph Context — {len(chunks)} excerpt(s) "
        f"from {len(files)} file(s)"
    )
    with st.expander(label, expanded=False):
        matched_dirs = payload.get("matched_directories", [])
        if matched_dirs:
            st.caption("**Matched directories**")
            st.dataframe(
                [
                    {"directory": item["path"], "score": item["score"]}
                    for item in matched_dirs
                ],
                use_container_width=True,
                hide_index=True,
            )

        st.caption("**Retrieved files & paths**")
        st.dataframe(
            [
                {
                    "file": chunk["file_name"],
                    "path": chunk["file_path"],
                    "directory": chunk["directory"],
                    "indexed_root": chunk["root"],
                    "lines": f"{chunk['start_line']}-{chunk['end_line']}",
                    "matched_by": chunk["match_reason"],
                    "score": chunk["score"],
                }
                for chunk in chunks
            ],
            use_container_width=True,
            hide_index=True,
        )

        st.caption("**Context passed to the LLM**")
        for index, chunk in enumerate(chunks, start=1):
            st.markdown(
                f"**[{index}] `{chunk['file_path']}`** "
                f"(lines {chunk['start_line']}-{chunk['end_line']}, "
                f"{chunk['match_reason']}, score {chunk['score']})"
            )
            st.code(chunk["text"], language=None)


def build_context_messages(messages):
    """
    Build LLM-compatible conversation history including tool calls and results.
    Reconstructs proper tool_calls assistant messages and tool result messages
    so the model has full context of previous tool interactions.
    """
    context = []
    for m in messages:
        if m["role"] == "user":
            context.append({"role": "user", "content": m["content"]})
        elif m["role"] == "assistant":
            events = m.get("events", [])
            has_tool_events = any(
                e.get("type") in ("tool_call", "tool_result") for e in events
            )
            if not has_tool_events:
                # Simple text-only response
                context.append({"role": "assistant", "content": m.get("content", "")})
            else:
                # Reconstruct tool call rounds from recorded events
                pending_calls = []
                for event in events:
                    if event["type"] == "tool_call":
                        pending_calls.append(event)
                    elif event["type"] == "tool_result":
                        # Flush pending calls as an assistant message on first result
                        if pending_calls:
                            context.append({
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": e.get("tool_call_id", f"call_{i}"),
                                        "type": "function",
                                        "function": {
                                            "name": e["tool_name"],
                                            "arguments": json.dumps(
                                                e.get("tool_args", {}),
                                                ensure_ascii=False,
                                            ),
                                        },
                                    }
                                    for i, e in enumerate(pending_calls)
                                ],
                            })
                            pending_calls = []
                        # Add tool result message
                        context.append({
                            "role": "tool",
                            "tool_call_id": event.get("tool_call_id", ""),
                            "name": event["tool_name"],
                            "content": json.dumps(
                                event.get("result", {}), ensure_ascii=False
                            ),
                        })
                # Add the final assistant text response
                if m.get("content"):
                    context.append({"role": "assistant", "content": m["content"]})
    return context

FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")


def file_refs_in(text: str):
    """Backticked tokens in the text that resolve to real files in the workspace."""
    refs = []
    for token in INLINE_CODE_RE.findall(text or ""):
        path = Path(token.strip())
        if not path.is_absolute():
            path = Path(st.session_state.workspace_dir) / path
        if path.is_file() and str(path) not in refs:
            refs.append(str(path))
    return refs


def render_file_refs(text: str, key: str):
    """Clickable buttons for files referenced in a message; open the side viewer."""
    for i, ref in enumerate(file_refs_in(text)):
        if st.button(f"\U0001F4C4 {Path(ref).name}", key=f"{key}_{i}", help=ref):
            st.session_state.view_file = ref
            st.session_state.view_snippet = text or ""
            st.rerun()


def render_file_viewer(container):
    """Side panel showing the full file with the referenced content highlighted."""
    path = st.session_state.get("view_file")
    with container:
        title_col, close_col = st.columns([5, 1])
        title_col.markdown(f"**\U0001F4C4 `{path}`**")
        if close_col.button("\u2716", key="close_viewer", help="Close file viewer"):
            st.session_state.view_file = None
            st.rerun()
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            st.error(f"Cannot read file: {exc}")
            return
        # Highlight the first code block from the message that appears in the file.
        start = end = -1
        for block in FENCED_BLOCK_RE.findall(st.session_state.get("view_snippet") or ""):
            block = block.strip("\n")
            found = text.find(block) if block else -1
            if found != -1:
                start, end = found, found + len(block)
                break
        if start == -1:
            st.code(text, language=None, line_numbers=True)
        else:
            st.caption(
                f"Highlighted lines {text.count(chr(10), 0, start) + 1}"
                f"-{text.count(chr(10), 0, end) + 1}"
            )
            body = (
                html.escape(text[:start])
                + "<mark>" + html.escape(text[start:end]) + "</mark>"
                + html.escape(text[end:])
            )
            st.markdown(
                f"<pre style='max-height:75vh;overflow:auto;font-size:0.8rem'>{body}</pre>",
                unsafe_allow_html=True,
            )


# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []

if "workspace_dir" not in st.session_state:
    st.session_state.workspace_dir = config.DEFAULT_WORKSPACE_DIR

if "kg_settings" not in st.session_state:
    st.session_state.kg_settings = {
        "uri": config.NEO4J_URI,
        "user": config.NEO4J_USER,
        "password": config.NEO4J_PASSWORD,
        "database": config.NEO4J_DATABASE,
        "trust_all_certificates": config.NEO4J_TRUST_ALL_CERTIFICATES,
    }

if "kg_use_context" not in st.session_state:
    st.session_state.kg_use_context = config.KG_AUTO_CONTEXT

if "kg_max_chunks" not in st.session_state:
    st.session_state.kg_max_chunks = config.KG_MAX_CONTEXT_CHUNKS

if "kg_folder_input" not in st.session_state:
    st.session_state.kg_folder_input = str(config.DEFAULT_WORKSPACE_DIR)

if "kg_last_ingestion" not in st.session_state:
    st.session_state.kg_last_ingestion = None

# Sidebar
with st.sidebar:
    st.markdown("### ⚙️ System & Engine")
    
    # Ollama Health Check
    is_online, installed_models = check_ollama_status(config.OLLAMA_BASE_URL)
    if is_online:
        st.markdown(f'<span class="status-badge-ok">🟢 Ollama Online ({config.OLLAMA_BASE_URL})</span>', unsafe_allow_html=True)
    else:
        st.markdown(f'<span class="status-badge-err">🔴 Ollama Offline</span>', unsafe_allow_html=True)
        st.warning(f"Ensure Ollama is running (`ollama serve` or `ollama run qwen3.5:2b`) at `{config.OLLAMA_BASE_URL}`.")

    # Model Selection
    available_model_options = []
    if is_online and installed_models:
        for m in installed_models:
            available_model_options.append(f"ollama_chat/{m}")
    if "ollama_chat/qwen3.5:2b" not in available_model_options:
        available_model_options.insert(0, "ollama_chat/qwen3.5:2b")
    if "ollama_chat/qwen3.8" not in available_model_options:
        available_model_options.insert(0, "ollama_chat/qwen3.8")
    
    # Add Gemini option
    available_model_options.append("gemini/gemini-2.5-flash")

    # Optional Vertex AI Gemini: shown only when GOOGLE_APPLICATION_CREDENTIALS
    # (service-account JSON key file) and GOOGLE_CLOUD_PROJECT are configured.
    if config.vertex_ai_configured():
        available_model_options.append(config.DEFAULT_VERTEX_GEMINI_MODEL)

    selected_model = st.selectbox(
        "Select Model / Engine:",
        options=available_model_options,
        index=0,
        help="Select local Ollama model, Google Gemini, or Vertex AI Gemini"
    )

    # Workspace directory selector
    st.markdown("---")
    st.markdown("### 📁 Workspace Root")
    workspace_input = st.text_input(
        "Target Directory for File Tools:",
        value=st.session_state.workspace_dir,
        help="The root folder the agent will read, find, and search within."
    )
    if workspace_input != st.session_state.workspace_dir:
        st.session_state.workspace_dir = workspace_input

    # Knowledge Graph (Neo4j)
    st.markdown("---")
    st.markdown("### 🕸️ Knowledge Graph (Neo4j)")

    with st.expander("🔌 Connection settings", expanded=False):
        kg_uri = st.text_input("Bolt URI", value=st.session_state.kg_settings["uri"])
        kg_user = st.text_input("User", value=st.session_state.kg_settings["user"])
        kg_password = st.text_input(
            "Password",
            value=st.session_state.kg_settings["password"],
            type="password",
        )
        kg_database = st.text_input(
            "Database", value=st.session_state.kg_settings["database"]
        )
        kg_trust_all = st.checkbox(
            "Trust all TLS certificates",
            value=st.session_state.kg_settings["trust_all_certificates"],
            help=(
                "Keep the connection encrypted but skip certificate "
                "verification. Use when a proxy or antivirus intercepts TLS "
                "and causes SSLCertVerificationError."
            ),
        )
        st.session_state.kg_settings = {
            "uri": kg_uri,
            "user": kg_user,
            "password": kg_password,
            "database": kg_database,
            "trust_all_certificates": kg_trust_all,
        }

    apply_neo4j_settings(**st.session_state.kg_settings)

    kg_status = get_store().verify_connection()
    if kg_status.get("connected"):
        st.markdown(
            f'<span class="status-badge-ok">🟢 Neo4j Connected ({config.NEO4J_URI})</span>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            '<span class="status-badge-err">🔴 Neo4j Offline</span>',
            unsafe_allow_html=True,
        )
        st.caption(kg_status.get("error", "Unknown connection error."))

    st.text_input(
        "Folder to add to the graph:",
        key="kg_folder_input",
        help="Absolute path (or path relative to the workspace root) of a folder to index.",
    )

    index_col, refresh_col = st.columns(2)
    with index_col:
        start_indexing = st.button("➕ Index Folder", use_container_width=True)
    with refresh_col:
        refresh_graph = st.button("🔄 Refresh Stats", use_container_width=True)

    if start_indexing:
        folder = st.session_state.kg_folder_input.strip()
        if not folder:
            st.warning("Enter a folder path first.")
        else:
            progress = st.empty()

            def _on_progress(stage, payload):
                progress.info(f"⏳ {stage}: {payload}")

            try:
                with st.spinner(f"Indexing `{folder}` into Neo4j..."):
                    ingestion = ingest_folder(
                        folder, progress_callback=_on_progress
                    )
                progress.empty()
                st.session_state.kg_last_ingestion = ingestion.as_dict()
                st.success(
                    f"Indexed `{ingestion.root}`: {ingestion.directories} folders, "
                    f"{ingestion.files} files, {ingestion.chunks} chunks."
                )
            except (FileNotFoundError, NotADirectoryError) as exc:
                progress.empty()
                st.error(f"❌ {exc}")
            except Neo4jUnavailableError as exc:
                progress.empty()
                st.error(f"❌ Neo4j error: {exc}")

    if st.session_state.kg_last_ingestion:
        with st.expander("📥 Last indexing run", expanded=False):
            st.json(st.session_state.kg_last_ingestion)

    if kg_status.get("connected") or refresh_graph:
        try:
            store = get_store()
            stats = store.graph_stats()
            st.caption(
                f"Graph: **{stats.get('directories', 0)}** folders · "
                f"**{stats.get('files', 0)}** files · "
                f"**{stats.get('chunks', 0)}** chunks"
            )

            roots = store.list_roots()
            if roots:
                st.markdown("**Indexed folders**")
                for root in roots:
                    root_col, delete_col = st.columns([4, 1])
                    with root_col:
                        st.caption(
                            f"`{root['path']}` — {root['files']} files, "
                            f"{root['directories']} folders"
                        )
                    with delete_col:
                        if st.button("🗑️", key=f"kg_delete_{root['path']}"):
                            store.delete_root(root["path"])
                            st.rerun()
            else:
                st.caption("No folders indexed yet.")
        except Neo4jUnavailableError as exc:
            st.caption(f"Graph stats unavailable: {exc}")

    st.session_state.kg_use_context = st.checkbox(
        "Attach graph context to questions",
        value=st.session_state.kg_use_context,
        help="Retrieve relevant files from the graph and pass them to the LLM as context.",
    )
    st.session_state.kg_max_chunks = st.slider(
        "Max context excerpts",
        min_value=1,
        max_value=20,
        value=st.session_state.kg_max_chunks,
    )

    # Active Tools Panel
    st.markdown("---")
    st.markdown("### 🛠️ Active Agent Tools")
    tool_metadata = get_tool_metadata()
    for tool_info in tool_metadata:
        with st.expander(f"🔧 `{tool_info['name']}`"):
            st.caption(tool_info["description"])
            st.code(f"Signature: {tool_info['name']}{tool_info['signature']}", language="python")

    # Session Reset
    st.markdown("---")
    if st.button("🗑️ Clear Chat & Reset Session", use_container_width=True):
        st.session_state.messages = []
        st.rerun()

# Main Header
st.markdown('<div class="main-header">Dev Throng AI</div>', unsafe_allow_html=True)
st.markdown('<div class="sub-header">Powered by Google Agent Development Kit, Ollama Local <code>qwen3.8</code>, File System Tools & Live Web Search</div>', unsafe_allow_html=True)

# Quick Prompt Suggestions (if conversation is empty)
if not st.session_state.messages:
    st.markdown("#### 💡 Quick Starters")
    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button("📊 Count Python files & lines", use_container_width=True):
            st.session_state.quick_prompt = "Search and count all Python files in the workspace and give me a summary of how many files exist and total matches."
    with col2:
        if st.button("📄 Read README overview", use_container_width=True):
            st.session_state.quick_prompt = "Find the main README.md in the repo, read the first 30 lines, and summarize what this repository is about."
    with col3:
        if st.button("🌐 Google Web Search for Qwen", use_container_width=True):
            st.session_state.quick_prompt = "Perform a web search using Google to find recent features, capabilities, and benchmarks of Qwen 2.5 and Qwen 3.5."

# Side file viewer: opens when a file reference in the chat is clicked
if st.session_state.get("view_file"):
    chat_col, viewer_col = st.columns([3, 2], gap="medium")
    render_file_viewer(viewer_col)
else:
    chat_col = st.container()

# Render Chat History
for msg_index, msg in enumerate(st.session_state.messages):
    with chat_col.chat_message(msg["role"], avatar="🧑‍💻" if msg["role"] == "user" else "🤖"):
        render_kg_retrieval(msg.get("kg_retrieval"))
        # Render intermediate events (reasoning, tool calls, tool results)
        if "events" in msg and msg["events"]:
            for event in msg["events"]:
                if event.get("type") == "reasoning":
                    with st.expander("💭 Model Reasoning", expanded=False):
                        st.markdown(event.get("content", ""))
                elif event.get("type") == "tool_call":
                    with st.expander(f"⚡ Executed `{event.get('tool_name', 'tool')}`", expanded=False):
                        st.write("**Inputs:**", event.get("tool_args", {}))
                elif event.get("type") == "tool_result":
                    with st.expander(f"✅ Result: `{event.get('tool_name', 'tool')}`", expanded=False):
                        st.json(event.get("result", {}))
        elif "tool_events" in msg and msg["tool_events"]:
            for event in msg["tool_events"]:
                with st.expander(f"🛠️ Tool Call: `{event['tool_name']}`", expanded=False):
                    st.write("**Arguments:**", event.get("tool_args", {}))
                    st.write("**Result:**")
                    st.json(event.get("result", {}))
        if msg.get("content"):
            st.markdown(msg["content"])
            render_file_refs(msg["content"], key=f"refs_{msg_index}")

# Handle Input
prompt_input = st.chat_input("Ask your agent to read files, search code, count occurrences, or search the web...")

# Check for quick prompt trigger
if "quick_prompt" in st.session_state and st.session_state.quick_prompt:
    prompt_input = st.session_state.quick_prompt
    st.session_state.quick_prompt = None

if prompt_input:
    # Append User Message
    st.session_state.messages.append({"role": "user", "content": prompt_input})
    with chat_col.chat_message("user", avatar="🧑‍💻"):
        st.markdown(prompt_input)

    # Retrieve knowledge graph context for this question
    kg_payload = None
    kg_context_prompt = ""
    if st.session_state.kg_use_context:
        with st.spinner("🕸️ Searching the knowledge graph..."):
            try:
                retrieval = retrieve_context(
                    prompt_input,
                    max_chunks=st.session_state.kg_max_chunks,
                )
                kg_payload = retrieval.as_dict()
                kg_context_prompt = build_context_prompt(retrieval)
            except Neo4jUnavailableError as exc:
                kg_payload = {"error": str(exc)}

    # Initialize Runner
    runner = AgentRunner(
        model_name=selected_model,
        workspace_dir=st.session_state.workspace_dir,
        extra_context=kg_context_prompt or None,
    )

    # Assistant response stream
    with chat_col.chat_message("assistant", avatar="🤖"):
        render_kg_retrieval(kg_payload)
        events_recorded = []
        status_placeholder = st.empty()
        
        # Track active expanders to dynamically collapse them
        active_reasoning = {"ph": None, "text": "", "collapsed": False}
        active_tool = {"ph": None, "name": "", "args": {}}
        answer_placeholder = st.empty()
        accumulated_answer = ""

        def collapse_active_reasoning():
            if active_reasoning["ph"] is not None and not active_reasoning["collapsed"]:
                with active_reasoning["ph"].container():
                    with st.expander("💭 Model Reasoning", expanded=False):
                        st.markdown(active_reasoning["text"])
                active_reasoning["collapsed"] = True
                active_reasoning["ph"] = None

        def collapse_active_tool():
            if active_tool["ph"] is not None:
                with active_tool["ph"].container():
                    with st.expander(f"⚡ Executed `{active_tool['name']}`", expanded=False):
                        st.write("**Inputs:**", active_tool["args"])
                active_tool["ph"] = None

        # Prepare full context including tool call/result history
        context_messages = build_context_messages(st.session_state.messages)

        final_text = ""

        for event in runner.run_turn(context_messages):
            if event.type == "status":
                status_placeholder.info(f"⏳ {event.data}")
            elif event.type == "reasoning_chunk":
                status_placeholder.empty()
                # Initialize or stream into active reasoning container
                if active_reasoning["ph"] is None:
                    active_reasoning["ph"] = st.empty()
                    active_reasoning["text"] = ""
                    active_reasoning["collapsed"] = False

                active_reasoning["text"] += event.data
                with active_reasoning["ph"].container():
                    with st.expander("💭 Model Reasoning", expanded=True):
                        st.markdown(active_reasoning["text"] + " ▌")

            elif event.type == "reasoning_end":
                # Finalize reasoning text inside the open container (remove blinking cursor)
                if active_reasoning["ph"] is not None and not active_reasoning["collapsed"]:
                    with active_reasoning["ph"].container():
                        with st.expander("💭 Model Reasoning", expanded=True):
                            st.markdown(active_reasoning["text"])

                if active_reasoning["text"]:
                    events_recorded.append({
                        "type": "reasoning",
                        "content": active_reasoning["text"]
                    })

            elif event.type == "reasoning":  # Fallback for full reasoning event
                status_placeholder.empty()
                collapse_active_reasoning()
                collapse_active_tool()

                r_ph = st.empty()
                active_reasoning["ph"] = r_ph
                active_reasoning["text"] = event.data
                active_reasoning["collapsed"] = False
                with r_ph.container():
                    with st.expander("💭 Model Reasoning", expanded=True):
                        st.markdown(event.data)

                events_recorded.append({
                    "type": "reasoning",
                    "content": event.data
                })
            elif event.type == "tool_call":
                status_placeholder.empty()
                # Immediately collapse the reasoning block when a tool call happens!
                collapse_active_reasoning()
                collapse_active_tool()

                t_ph = st.empty()
                active_tool["ph"] = t_ph
                active_tool["name"] = event.tool_name
                active_tool["args"] = event.tool_args
                with t_ph.container():
                    with st.expander(f"⚡ Executing `{event.tool_name}`...", expanded=True):
                        st.write("**Inputs:**", event.tool_args)

                events_recorded.append({
                    "type": "tool_call",
                    "tool_name": event.tool_name,
                    "tool_args": event.tool_args,
                    "tool_call_id": event.tool_call_id,
                })
            elif event.type == "tool_result":
                # Tool execution finished, collapse the execution expander
                collapse_active_tool()

                with st.expander(f"✅ Result: `{event.tool_name}`", expanded=False):
                    st.json(event.data)

                events_recorded.append({
                    "type": "tool_result",
                    "tool_name": event.tool_name,
                    "result": event.data,
                    "tool_call_id": event.tool_call_id,
                })
            elif event.type == "content_chunk":
                status_placeholder.empty()
                # When final answer starts streaming, collapse reasoning!
                collapse_active_reasoning()
                collapse_active_tool()

                accumulated_answer += event.data
                answer_placeholder.markdown(accumulated_answer + " ▌")

            elif event.type == "final_answer":
                status_placeholder.empty()
                # Collapse any open reasoning or tool expanders when done
                collapse_active_reasoning()
                collapse_active_tool()

                final_text = event.data
                answer_placeholder.markdown(final_text)

            elif event.type == "error":
                status_placeholder.empty()
                collapse_active_reasoning()
                collapse_active_tool()

                st.error(f"❌ {event.data}")
                final_text = f"An error occurred: {event.data}"

        # Ensure all are collapsed when turn finishes
        collapse_active_reasoning()
        collapse_active_tool()
        if final_text:
            answer_placeholder.markdown(final_text)
            render_file_refs(final_text, key="refs_live")

        # Save assistant message to history
        st.session_state.messages.append({
            "role": "assistant",
            "content": final_text,
            "events": events_recorded,
            "kg_retrieval": kg_payload,
        })
