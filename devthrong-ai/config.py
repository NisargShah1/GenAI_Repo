import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env if present
load_dotenv()

# Base paths
PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

# Ollama settings
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
DEFAULT_OLLAMA_MODEL = os.getenv("DEFAULT_OLLAMA_MODEL", "ollama_chat/qwen3.8")
OLLAMA_RAW_MODEL_NAME = os.getenv("OLLAMA_RAW_MODEL_NAME", "qwen3.8")

# Context window requested from Ollama. Ollama's default (4096) is too small
# for tool schemas + knowledge graph context + tool results; when the prompt
# exceeds it, Ollama prunes messages server-side and can drop the user query,
# which makes qwen3.x chat templates fail with
# "no user query found in messages".
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", 16384))

# Upper bound on a single tool result fed back to the model, keeping the
# conversation within the model context window.
MAX_TOOL_RESULT_CHARS = int(os.getenv("MAX_TOOL_RESULT_CHARS", 8_000))

# Google Gemini fallback settings (optional)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
DEFAULT_GEMINI_MODEL = os.getenv("DEFAULT_GEMINI_MODEL", "gemini-2.5-flash")

# Vertex AI settings (optional). Auth uses a service-account JSON key file
# (GOOGLE_APPLICATION_CREDENTIALS) plus the GCP project id
# (GOOGLE_CLOUD_PROJECT). The Vertex model option only appears when both
# are configured.
GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
VERTEX_LOCATION = os.getenv("VERTEX_LOCATION", "us-central1")
DEFAULT_VERTEX_GEMINI_MODEL = os.getenv(
    "DEFAULT_VERTEX_GEMINI_MODEL", "vertex_ai/gemini-3.5-flash"
)


def vertex_ai_configured() -> bool:
    """Vertex AI is usable when the key file exists and a project is set."""
    return bool(
        GOOGLE_CLOUD_PROJECT
        and GOOGLE_APPLICATION_CREDENTIALS
        and Path(GOOGLE_APPLICATION_CREDENTIALS).is_file()
    )

# Default workspace directory for file tools
DEFAULT_WORKSPACE_DIR = os.getenv("WORKSPACE_DIR", str(REPO_ROOT))


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_set(name: str, default: set) -> set:
    raw = os.getenv(name)
    if not raw:
        return default
    return {item.strip() for item in raw.split(",") if item.strip()}


# ---------------------------------------------------------------------------
# Neo4j knowledge graph
# ---------------------------------------------------------------------------
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
# NEO4J_USERNAME is the name Neo4j Aura uses in its downloaded credentials file.
NEO4J_USER = (
    os.getenv("NEO4J_USER") or os.getenv("NEO4J_USERNAME") or "neo4j"
)
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
NEO4J_CONNECTION_TIMEOUT = _env_int("NEO4J_CONNECTION_TIMEOUT", 15)
# TLS handling for remote instances (Aura) behind proxies with custom CAs.
NEO4J_CA_CERT_FILE = os.getenv("NEO4J_CA_CERT_FILE", "").strip()
NEO4J_TRUST_ALL_CERTIFICATES = _env_bool("NEO4J_TRUST_ALL_CERTIFICATES", False)

# Automatically attach graph context to every question when the graph is ready.
KG_AUTO_CONTEXT = _env_bool("KG_AUTO_CONTEXT", True)

# Ingestion limits
KG_MAX_FILE_SIZE_BYTES = _env_int("KG_MAX_FILE_SIZE_BYTES", 1_000_000)
KG_MAX_FILES_PER_ROOT = _env_int("KG_MAX_FILES_PER_ROOT", 5_000)
KG_MAX_DEPTH = _env_int("KG_MAX_DEPTH", 12)
KG_WRITE_BATCH_SIZE = _env_int("KG_WRITE_BATCH_SIZE", 500)

# Chunking
KG_CHUNK_LINES = _env_int("KG_CHUNK_LINES", 60)
KG_CHUNK_OVERLAP_LINES = _env_int("KG_CHUNK_OVERLAP_LINES", 10)
KG_MAX_CHUNK_CHARS = _env_int("KG_MAX_CHUNK_CHARS", 4_000)

# Retrieval
KG_MAX_CONTEXT_CHUNKS = _env_int("KG_MAX_CONTEXT_CHUNKS", 6)
KG_MAX_CONTEXT_CHARS = _env_int("KG_MAX_CONTEXT_CHARS", 12_000)
KG_MAX_FILE_MATCHES = _env_int("KG_MAX_FILE_MATCHES", 10)
KG_MAX_DIRECTORY_MATCHES = _env_int("KG_MAX_DIRECTORY_MATCHES", 10)
KG_CHUNKS_PER_MATCHED_FILE = _env_int("KG_CHUNKS_PER_MATCHED_FILE", 2)
KG_DIRECTORY_MATCH_BOOST = _env_float("KG_DIRECTORY_MATCH_BOOST", 1.5)
KG_FILE_MATCH_BOOST = _env_float("KG_FILE_MATCH_BOOST", 2.5)
KG_PATH_ONLY_BASE_SCORE = _env_float("KG_PATH_ONLY_BASE_SCORE", 0.5)
KG_CONTENT_SCORE_WEIGHT = _env_float("KG_CONTENT_SCORE_WEIGHT", 3.0)

KG_EXCLUDED_DIRS = _env_set(
    "KG_EXCLUDED_DIRS",
    {
        ".git", ".hg", ".svn", ".idea", ".vscode", "__pycache__", ".pytest_cache",
        ".mypy_cache", ".ruff_cache", "node_modules", ".venv", "venv", "env",
        "dist", "build", "target", ".next", ".gradle", ".terraform", "site-packages",
    },
)

KG_EXCLUDED_FILES = _env_set(
    "KG_EXCLUDED_FILES",
    {
        "*.pyc", "*.pyo", "*.so", "*.dll", "*.dylib", "*.class", "*.jar", "*.war",
        "*.zip", "*.tar", "*.gz", "*.bz2", "*.7z", "*.rar", "*.exe", "*.bin",
        "*.png", "*.jpg", "*.jpeg", "*.gif", "*.bmp", "*.ico", "*.svg", "*.webp",
        "*.mp3", "*.mp4", "*.mov", "*.avi", "*.pdf", "*.woff", "*.woff2", "*.ttf",
        "*.db", "*.sqlite", "*.sqlite3", "*.lock", ".DS_Store",
    },
)

KG_TEXT_EXTENSIONS = _env_set(
    "KG_TEXT_EXTENSIONS",
    {
        ".py", ".ipynb", ".java", ".kt", ".scala", ".groovy", ".js", ".jsx", ".ts",
        ".tsx", ".vue", ".go", ".rs", ".rb", ".php", ".cs", ".c", ".h", ".cpp",
        ".hpp", ".m", ".swift", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".sql",
        ".md", ".mdx", ".rst", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini",
        ".cfg", ".conf", ".properties", ".env", ".xml", ".html", ".htm", ".css",
        ".scss", ".less", ".csv", ".tsv", ".graphql", ".proto", ".tf", ".gradle",
    },
)

KG_TEXT_FILENAMES = _env_set(
    "KG_TEXT_FILENAMES",
    {
        "dockerfile", "makefile", "procfile", "readme", "license", "changelog",
        ".gitignore", ".dockerignore", ".env.example", "requirements.txt",
    },
)
