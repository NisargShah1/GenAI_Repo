import inspect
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
)
from tools.web_search_tools import google_web_search
from tools.knowledge_graph_tools import (
    search_knowledge_graph,
    list_knowledge_graph_folders,
)


# Keep this instruction deliberately small: tool descriptions carry the details.
AGENT_SYSTEM_INSTRUCTION = """
Use the most specific available tool. Never invent or concatenate tool names.
File routing: read_file=read content; find_files=find by filename; list_directory=list folders/files;
search_and_count=exact content search; fuzzy_search_content=fuzzy content search;
write_file=create new file; edit_file=targeted existing-file edit; update_file=whole/larger replacement.
Knowledge graph: search_knowledge_graph=semantic/keyword lookup over folders the user indexed in Neo4j;
list_knowledge_graph_folders=see which folders are indexed. Use them when a question refers to indexed
folders or files, and cite the returned paths.
Call multiple tools separately when needed. Inspect before editing when location/content is unclear.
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
        update_file,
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