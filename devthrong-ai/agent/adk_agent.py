import inspect
import platform
from typing import List, Callable, Dict, Any, Optional

import config
from tools.system_tools import (
    read_file,
    find_files,
    search_and_count,
    list_directory,
    fuzzy_search_content,
    write_file,
    update_file,
    edit_file,
    multi_edit_file,
    create_directory,
    delete_path,
    move_path,
    copy_path,
    get_system_info,
    run_command,
    default_shell,
)
from tools.web_search_tools import google_web_search
from tools.knowledge_graph_tools import (
    search_knowledge_graph,
    list_knowledge_graph_folders,
)


# Keep this instruction deliberately small: tool descriptions carry the details.
AGENT_SYSTEM_INSTRUCTION = f"""
You are a coding agent. Work in a loop until the user's goal is fully achieved:
1. Reason: restate the goal and what is still missing.
2. Think: check what the last tool results tell you.
3. Plan: pick the smallest next step and the exact tool for it.
4. Act: call that tool; request independent tools together (they run in parallel).
Repeat the loop on every turn. Do not stop or answer until the goal is achieved;
only then reply with a concise, accurate Markdown answer.
Use the most specific available tool; never invent or concatenate tool names.
Inspect before editing when the location or content is unclear. Never delete outside what was asked.
Host: {platform.system()}, shell {default_shell()} - write commands in that shell's syntax.
""".strip()


def get_available_tools() -> List[Callable]:
    """Return tools exposed to the agent."""
    return [
        read_file,
        find_files,
        list_directory,
        search_and_count,
        fuzzy_search_content,
        write_file,
        edit_file,
        multi_edit_file,
        update_file,
        create_directory,
        move_path,
        copy_path,
        delete_path,
        run_command,
        get_system_info,
        google_web_search,
        search_knowledge_graph,
        list_knowledge_graph_folders,
    ]


def get_tool_metadata() -> List[Dict[str, Any]]:
    """Return tool names, full docstrings, and signatures for the UI."""
    metadata = []
    for tool in get_available_tools():
        metadata.append({
            "name": tool.__name__,
            "description": inspect.getdoc(tool) or "No description.",
            "signature": str(inspect.signature(tool)),
        })
    return metadata


def create_adk_agent(
    model_name: Optional[str] = None,
    instruction: Optional[str] = None,
    custom_tools: Optional[List[Callable]] = None,
):
    """Create the ADK agent with the local model/Gemini and file/web tools."""
    selected_model = model_name or config.DEFAULT_OLLAMA_MODEL
    agent_instruction = instruction or AGENT_SYSTEM_INSTRUCTION
    tools_to_use = (
        custom_tools
        if custom_tools is not None
        else get_available_tools()
    )

    try:
        from google.adk.agents.llm_agent import Agent
        from google.adk.models.lite_llm import LiteLlm

        agent = Agent(
            name="Google_ADK_Local_Agent",
            model=LiteLlm(model=selected_model),
            instruction=agent_instruction,
            tools=tools_to_use,
        )
        return agent
    except Exception as e:
        return {
            "name": "Google_ADK_Local_Agent",
            "model_name": selected_model,
            "instruction": agent_instruction,
            "tools": tools_to_use,
            "error": str(e),
        }