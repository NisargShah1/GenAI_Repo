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

# Google Gemini fallback settings (optional)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", ""))
DEFAULT_GEMINI_MODEL = os.getenv("DEFAULT_GEMINI_MODEL", "gemini-2.5-flash")

# Default workspace directory for file tools
DEFAULT_WORKSPACE_DIR = os.getenv("WORKSPACE_DIR", str(REPO_ROOT))
