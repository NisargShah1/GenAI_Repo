import os
import json
import time
import requests
import streamlit as st
from pathlib import Path
import config
from agent.runner import AgentRunner, AgentEvent
from agent.adk_agent import get_tool_metadata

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

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []

if "workspace_dir" not in st.session_state:
    st.session_state.workspace_dir = config.DEFAULT_WORKSPACE_DIR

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

    selected_model = st.selectbox(
        "Select Model / Engine:",
        options=available_model_options,
        index=0,
        help="Select local Ollama model or Google Gemini"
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

# Render Chat History
for msg in st.session_state.messages:
    with st.chat_message(msg["role"], avatar="🧑‍💻" if msg["role"] == "user" else "🤖"):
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

# Handle Input
prompt_input = st.chat_input("Ask your agent to read files, search code, count occurrences, or search the web...")

# Check for quick prompt trigger
if "quick_prompt" in st.session_state and st.session_state.quick_prompt:
    prompt_input = st.session_state.quick_prompt
    st.session_state.quick_prompt = None

if prompt_input:
    # Append User Message
    st.session_state.messages.append({"role": "user", "content": prompt_input})
    with st.chat_message("user", avatar="🧑‍💻"):
        st.markdown(prompt_input)

    # Initialize Runner
    runner = AgentRunner(
        model_name=selected_model,
        workspace_dir=st.session_state.workspace_dir
    )

    # Assistant response stream
    with st.chat_message("assistant", avatar="🤖"):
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

        # Save assistant message to history
        st.session_state.messages.append({
            "role": "assistant",
            "content": final_text,
            "events": events_recorded
        })
