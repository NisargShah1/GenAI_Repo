# 🤖 Google ADK Local Agent (Qwen 3.5 + Streamlit)

An autonomous AI Agent built with **Google Agent Development Kit (ADK)** and the local **Qwen 3.5** (`qwen3.5:2b`) model running via **Ollama**, featuring local file system tools and Google Web Search capabilities wrapped in a modern **Streamlit** user interface.

---

## 🌟 Key Features

- **Google Agent Development Kit (ADK)**: Built using Google ADK abstractions (`Agent`, `LiteLlm` bridge, and tool calling).
- **Local & Privacy-Focused**: Runs completely locally on your hardware with `ollama run qwen3.5:2b`.
- **System File Tools**:
  - `read_file`: Read specified lines/ranges with bounds checking.
  - `find_files`: Find files matching globs and patterns across the project.
  - `search_and_count`: Grep and count occurrences, line hits, and matching files.
  - `list_directory`: Explore project tree structures.
- **Google / Live Web Search**:
  - `google_web_search`: Live search tool providing web snippets, titles, and reference links.
- **Interactive Streamlit Web UI**:
  - Real-time Ollama status monitor and model switcher.
  - Step-by-step tool execution accordions with input arguments & output JSON data.
  - Quick action prompt starters.

---

## 🏗️ Architecture

```
User -> Streamlit Web UI (app.py)
          └── AgentRunner (agent/runner.py)
                └── Google ADK Agent (agent/adk_agent.py)
                      ├── LiteLLM Adapter -> Ollama (qwen3.5:2b @ localhost:11434)
                      └── Active Tools:
                            ├── System Tools (read, find, search_and_count, list)
                            └── Web Search (Google / DuckDuckGo live search)
```

---

## 🚀 Quickstart Guide

### 1. Start Ollama and Load Model
Make sure Ollama is installed and running:
```bash
ollama run qwen3.5:2b
```

### 2. Setup Python Environment
```bash
# Navigate to the project directory
cd Google_ADK_Local_Agent

# Activate virtual environment
# On Windows:
.venv\Scripts\activate

# Install dependencies (if not already installed)
pip install -r requirements.txt
```

### 3. (Optional) Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Settings include `OLLAMA_BASE_URL` (`http://localhost:11434`), `DEFAULT_OLLAMA_MODEL` (`ollama_chat/qwen3.5:2b`), and optional `GEMINI_API_KEY`.

### 4. Run the Streamlit Application
```bash
streamlit run app.py
```
Open your browser at `http://localhost:8501`.

---

## 🛠️ Tool Reference

| Tool | Parameters | Description |
| :--- | :--- | :--- |
| `read_file` | `filepath`, `start_line=1`, `max_lines=200` | Read bounded lines of a target file. |
| `find_files` | `pattern`, `directory="."`, `recursive=True` | Search for files by name/glob (e.g. `*.py`). |
| `search_and_count` | `query`, `directory="."`, `file_pattern="*"`, `is_regex=False` | Search file contents and return match counts & snippets. |
| `list_directory` | `directory="."`, `max_depth=2` | List files and folders with size and counts. |
| `google_web_search` | `query`, `max_results=5` | Live web search returning titles, snippets, and URLs. |

---

## 📁 Project Structure

```
Google_ADK_Local_Agent/
├── config.py                 # Configuration & environment loader
├── requirements.txt          # Dependencies
├── .env.example              # Environment template
├── README.md                 # Documentation
├── app.py                    # Streamlit Web App
├── agent/
│   ├── __init__.py
│   ├── adk_agent.py          # ADK Agent definition & tool binding
│   └── runner.py             # Execution coordinator & tool-calling loop
└── tools/
    ├── __init__.py
    ├── system_tools.py       # Read, Find, Search & Count tools
    └── web_search_tools.py   # Google Web Search tool
```
