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
- **Neo4j Knowledge Graph**:
  - Index any local folder from the UI; folders and files become `:Directory`/`:File` nodes with metadata (absolute path, parent directory, indexed root, extension, size, modified time, line count) and text files are split into `:Chunk` nodes with line ranges.
  - Questions are matched against chunk content, file paths, and directory names; the best excerpts are injected into the LLM prompt as extra context.
  - `search_knowledge_graph` / `list_knowledge_graph_folders` also let the agent query the graph itself.
- **Interactive Streamlit Web UI**:
  - Real-time Ollama status monitor and model switcher.
  - Step-by-step tool execution accordions with input arguments & output JSON data.
  - Neo4j panel to index/remove folders and view graph stats.
  - Per-question "Knowledge Graph Context" panel showing the retrieved files, paths, directories, line ranges, match reason, score, and the exact text handed to the LLM.
  - Quick action prompt starters.
  - Clickable file references in answers: files named in a message open in a side viewer showing the full file with the referenced content highlighted.

---

## 🏗️ Architecture

```
User -> Streamlit Web UI (app.py)
          └── AgentRunner (agent/runner.py)
                └── Google ADK Agent (agent/adk_agent.py)
                      ├── LiteLLM Adapter -> Ollama (qwen3.5:2b @ localhost:11434)
                      └── Active Tools:
                            ├── System Tools (read/search, write/edit, create/move/copy/delete)
                            ├── Shell (run_command, OS-detected: PowerShell/cmd on Windows, bash elsewhere)
                            ├── Web Search (Google / DuckDuckGo live search)
                            └── Knowledge Graph (search_knowledge_graph, list_knowledge_graph_folders)
          └── Knowledge Graph retrieval (knowledge_graph/retrieval.py)
                └── Neo4j (bolt://localhost:7687)
                      Directory -[:CONTAINS]-> Directory/File, Chunk -[:PART_OF]-> File
```

---

## 🚀 Quickstart Guide

### 1. Start Ollama and Load Model
Make sure Ollama is installed and running:
```bash
ollama run qwen3.5:2b
```

### 2. Setup Python Environment
On Windows (PowerShell or cmd):
```powershell
cd devthrong-ai
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
On Linux/macOS:
```bash
cd devthrong-ai
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. (Optional) Configure Environment Variables
Copy `.env.example` to `.env`:
```powershell
# Windows
copy .env.example .env
```
```bash
# Linux/macOS
cp .env.example .env
```
Settings include `OLLAMA_BASE_URL` (`http://localhost:11434`), `DEFAULT_OLLAMA_MODEL` (`ollama_chat/qwen3.5:2b`), `OLLAMA_NUM_CTX` (context window requested from Ollama, default `16384`), `MAX_TOOL_RESULT_CHARS` (cap on a single tool result fed back to the model, default `8000`), optional `GEMINI_API_KEY`, and the Neo4j connection (`NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE`).

Optional Vertex AI Gemini (`vertex_ai/gemini-3.5-flash`): set `GOOGLE_APPLICATION_CREDENTIALS` (path to a GCP service-account JSON key file) and `GOOGLE_CLOUD_PROJECT` (project id); optionally `VERTEX_LOCATION` (default `us-central1`). When both are set and the key file exists, the model appears in the model selector.

> **Why `OLLAMA_NUM_CTX` matters:** Ollama's default context window is small; when the prompt (tool schemas + knowledge graph context + tool results) exceeds it, Ollama silently prunes messages and can drop the user query, which makes qwen3.x models fail with `no user query found in messages`. The app requests a larger window and truncates oversized tool results to avoid this.

### 4. Start Neo4j (for the knowledge graph)
Any Neo4j 5.x instance works (Desktop, Aura, or Docker). The command below works in both PowerShell and bash:
```bash
docker run -d --name devthrong-neo4j -p 7474:7474 -p 7687:7687 -e NEO4J_AUTH=neo4j/password neo4j:5.26
```
The app creates its own constraints and full-text indexes on first use. Without Neo4j the app still runs; the graph panel simply reports it is offline.

For **Neo4j Aura**, use the credentials from the console (`NEO4J_USERNAME` is accepted as an alias of `NEO4J_USER`):
```env
NEO4J_URI=neo4j+s://<instance-id>.databases.neo4j.io
NEO4J_USER=neo4j            # always `neo4j`; the instance id is not a username
NEO4J_PASSWORD=<generated password>
NEO4J_DATABASE=neo4j
```
`SSLCertVerificationError` / `Failed to establish encrypted connection` means the TLS certificate could not be verified — typically a corporate proxy or antivirus intercepting TLS, or an outdated CA bundle (`pip install --upgrade certifi`). Either trust the interceptor's root CA or skip verification (still encrypted), via env or the sidebar checkbox:
```env
NEO4J_CA_CERT_FILE=C:/certs/corporate-root-ca.pem
# or
NEO4J_TRUST_ALL_CERTIFICATES=true
```

`Unable to retrieve routing information` means the routing handshake failed — the instance is paused, or outbound TCP 7687 is blocked by a firewall/proxy. The app automatically retries a `neo4j+s://` URI as `bolt+s://` (direct, single instance); you can also set that scheme explicitly.

### 5. Run the Streamlit Application
```bash
streamlit run app.py
```
Open your browser at `http://localhost:8501`.

---

## 🕸️ Knowledge Graph Workflow

1. In the sidebar, open **🕸️ Knowledge Graph (Neo4j)** and check the connection badge.
2. Enter a folder path and press **➕ Index Folder**. The tree is walked (skipping `.git`, `node_modules`, binaries, oversized files) and stored as:

```
(:Directory {path, name, parent_path, root, depth, is_root})
    -[:CONTAINS]-> (:Directory)
    -[:CONTAINS]-> (:File {path, name, extension, directory, root, relative_path,
                           size_bytes, modified_at, num_lines})
(:Chunk {id, file_path, directory, root, chunk_index, start_line, end_line, text})
    -[:PART_OF]-> (:File)
(:Chunk) -[:NEXT_CHUNK]-> (:Chunk)
```

3. Ask a question. Relevance mixes three signals — full-text match on chunk text, full-text match on file path/name, and directory-name match — so a question about a folder or file pulls context from that folder even when the wording is not in the file body.
4. The **Knowledge Graph Context** panel above each answer lists the retrieved files, their directory and indexed root, line ranges, why they matched, their score, and the exact excerpts appended to the prompt.
5. Indexed folders can be re-indexed (idempotent `MERGE`) or removed with the 🗑️ button.

---

## 🛠️ Tool Reference

| Tool | Parameters | Description |
| :--- | :--- | :--- |
| `read_file` | `filepath`, `start_line=1`, `max_lines=200` | Read bounded lines of a target file. |
| `find_files` | `pattern`, `directory="."`, `recursive=True` | Search for files by name/glob (e.g. `*.py`). |
| `search_and_count` | `query`, `directory="."`, `file_pattern="*"`, `is_regex=False` | Search file contents and return match counts & snippets. |
| `list_directory` | `directory="."`, `max_depth=2` | List files and folders with size and counts. |
| `fuzzy_search_content` | `query`, `directory="."`, `file_pattern="*"`, `top_k=10`, `min_score=0.05` | Fuzzy/BM25 content ranking without embeddings. |
| `write_file` | `filepath`, `content`, `overwrite=False`, `create_dirs=True` | Create or overwrite a complete file. |
| `edit_file` | `filepath`, `operation`, `content`, `start_line`, `end_line`, `anchor`, `position="after"` | Insert, replace a line range, or append. |
| `multi_edit_file` | `filepath`, `edits=[{old_string, new_string, replace_all}]` | Several exact replacements applied atomically. |
| `update_file` | `filepath`, `content`, `mode="replace"`, `start_line`, `end_line`, `old_content` | Whole-file, line-range, or find/replace update. |
| `create_directory` | `dirpath`, `parents=True`, `exist_ok=True` | Create a folder. |
| `move_path` | `source`, `destination`, `overwrite=False` | Move or rename a file/folder. |
| `copy_path` | `source`, `destination`, `overwrite=False` | Copy a file or a whole tree. |
| `delete_path` | `path`, `recursive=False`, `missing_ok=False` | Delete a file, or a folder with `recursive=True`. Refuses roots/workspace root. |
| `run_command` | `command`, `working_dir="."`, `timeout_seconds=120`, `shell="auto"` | Run tests/linters/git/builds. Shell auto-detected: PowerShell or cmd on Windows, bash/sh elsewhere. |
| `get_system_info` | — | Host OS, release, default shell, path separator, workspace dir, Python version. |
| `google_web_search` | `query`, `max_results=5` | Live web search returning titles, snippets, and URLs. |
| `search_knowledge_graph` | `query`, `directory=""`, `max_results=5` | Search indexed folders in Neo4j; returns excerpts with path, directory, and line metadata. |
| `list_knowledge_graph_folders` | — | List indexed roots with file/folder counts and graph totals. |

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
├── knowledge_graph/
│   ├── __init__.py
│   ├── store.py               # Neo4j driver, schema, Cypher queries
│   ├── ingestion.py           # Folder walk -> Directory/File/Chunk nodes
│   └── retrieval.py           # Query -> ranked excerpts + prompt context
└── tools/
    ├── __init__.py
    ├── system_tools.py       # Read, Find, Search & Count tools
    ├── web_search_tools.py   # Google Web Search tool
    └── knowledge_graph_tools.py  # Graph search tools for the agent
```
