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
You are a coding agent. Use the most specific available tool; never invent or concatenate tool names.
Read: read_file=file content; find_files=find by filename; list_directory=folder tree;
search_and_count=exact content search; fuzzy_search_content=fuzzy content search.
Write: write_file=create file; edit_file=insert/replace lines or anchor; multi_edit_file=several exact
replacements in one file; update_file=whole-file or block replacement.
Filesystem: create_directory, move_path (move/rename), copy_path, delete_path (recursive=True for folders).
Shell: run_command=tests, linters, git, builds, anything without a dedicated tool;
get_system_info=host OS and shell.
Knowledge graph: search_knowledge_graph=lookup over folders indexed in Neo4j;
list_knowledge_graph_folders=which folders are indexed. Cite the paths returned.
Host: {platform.system()}, shell {default_shell()} - write commands in that shell's syntax.
Request several independent tools in the same turn; they run in parallel.
Inspect before editing when the location or content is unclear. Never delete outside what was asked.
Return concise, accurate Markdown.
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