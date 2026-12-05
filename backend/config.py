"""Application configuration for PostgreSQL/pgvector, Redis, Ollama/Gemini AI, and OAuth."""

from functools import lru_cache
from pathlib import Path

from llama_index.core import Settings as LlamaSettings
from llama_index.core.node_parser import SentenceSplitter
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class AppSettings(BaseSettings):
    """Typed application settings loaded from `.env` and environment variables."""

    APP_NAME: str = "Enterprise AI Platform"
    APP_VERSION: str = "2.0.0"

    AI_PROVIDER: str = "ollama"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_CHAT_MODEL: str = "qwen3:8b"
    OLLAMA_EMBED_MODEL: str = "qwen3-embedding:0.6b"
    OLLAMA_TEMPERATURE: float = 0.1

    GOOGLE_API_KEY: str = ""
    GEMINI_MODEL: str = "models/gemini-2.5-flash"
    GEMINI_EMBEDDING_MODEL: str = "models/gemini-embedding-001"
    GEMINI_TEMPERATURE: float = 0.1
    EMBEDDING_DIM: int = 1024

    CHUNK_SIZE: int = 1024
    CHUNK_OVERLAP: int = 200
    TOP_K: int = 8

    HYBRID_SEARCH_ENABLED: bool = True
    VECTOR_WEIGHT: float = 0.6
    KEYWORD_WEIGHT: float = 0.4
    BM25_WEIGHT: float | None = None

    DATABASE_URL: str = (
        "postgresql+pg8000://enterprise_user:enterprise_pass@localhost:5432/enterprise_ai"
    )
    REDIS_URL: str = "redis://localhost:6379/0"

    DOCUMENTS_DIR: Path = BASE_DIR / "data" / "documents"
    TOKEN_KEY_PATH: Path = BASE_DIR / "data" / ".token_key"

    FRONTEND_URL: str = "http://127.0.0.1:5173"
    BACKEND_URL: str = "http://localhost:8000"
    CORS_ORIGINS: str = ""
    TOKEN_ENCRYPTION_KEY: str = ""
    DEFAULT_ORG_ID: str = "org_default"
    DEFAULT_ORG_NAME: str = "Default Organization"

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_CALENDAR_CLIENT_ID: str = ""
    GOOGLE_CALENDAR_CLIENT_SECRET: str = ""
    SLACK_CLIENT_ID: str = ""
    SLACK_CLIENT_SECRET: str = ""
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    NOTION_CLIENT_ID: str = ""
    NOTION_CLIENT_SECRET: str = ""
    MICROSOFT_CLIENT_ID: str = ""
    MICROSOFT_CLIENT_SECRET: str = ""
    MICROSOFT_TENANT_ID: str = "common"
    LINKEDIN_CLIENT_ID: str = ""
    LINKEDIN_CLIENT_SECRET: str = ""
    CONNECTOR_SYNC_LIMIT: int = 50

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def active_ai_provider(self) -> str:
        """Return normalized active AI provider (`ollama` or `gemini`)."""
        prov = (self.AI_PROVIDER or "ollama").strip().lower()
        return prov if prov in {"ollama", "gemini"} else "ollama"

    @property
    def active_chat_model(self) -> str:
        if self.active_ai_provider == "ollama":
            return self.OLLAMA_CHAT_MODEL.strip() or "qwen3:8b"
        return self.GEMINI_MODEL.strip() or "models/gemini-2.5-flash"

    @property
    def active_embed_model(self) -> str:
        if self.active_ai_provider == "ollama":
            return self.OLLAMA_EMBED_MODEL.strip() or "qwen3-embedding:0.6b"
        return self.GEMINI_EMBEDDING_MODEL.strip() or "models/gemini-embedding-001"

    @property
    def allowed_cors_origins(self) -> list[str]:
        origins: list[str] = []
        for raw in [self.FRONTEND_URL, *self.CORS_ORIGINS.split(",")]:
            val = raw.strip().rstrip("/")
            if val and val not in origins:
                origins.append(val)
        return origins

    def org_documents_dir(self, organization_id: str | None = None) -> Path:
        """Return isolated local documents directory for the given organization."""
        org_id = (organization_id or self.DEFAULT_ORG_ID).strip() or self.DEFAULT_ORG_ID
        if org_id == self.DEFAULT_ORG_ID:
            target = self.DOCUMENTS_DIR
        else:
            safe_org = "".join(ch for ch in org_id if ch.isalnum() or ch in ("_", "-")) or "org"
            target = self.DOCUMENTS_DIR.parent / "workspaces" / safe_org / "documents"
        target.mkdir(parents=True, exist_ok=True)
        return target

    @property
    def effective_keyword_weight(self) -> float:
        return self.BM25_WEIGHT if self.BM25_WEIGHT is not None else self.KEYWORD_WEIGHT

    def ensure_directories(self) -> None:
        """Create required local upload and key directories if they do not exist."""
        self.DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)
        self.TOKEN_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)

    def validate_api_key(self) -> None:
        """Ensure the configured primary AI provider has required settings."""
        if self.active_ai_provider == "ollama":
            if not self.OLLAMA_BASE_URL.strip() or not self.OLLAMA_CHAT_MODEL.strip():
                raise ValueError(
                    "OLLAMA_BASE_URL and OLLAMA_CHAT_MODEL must be set in .env when AI_PROVIDER=ollama."
                )
            return
        key = self.GOOGLE_API_KEY.strip()
        if not key or key == "your_google_api_key_here":
            raise ValueError(
                "GOOGLE_API_KEY is not configured. Set a valid key in .env."
            )

    def oauth_credentials(self, provider: str) -> tuple[str, str]:
        """Return (client_id, client_secret) for an OAuth provider."""
        if provider == "google_calendar":
            cal_id = self.GOOGLE_CALENDAR_CLIENT_ID.strip()
            cal_secret = self.GOOGLE_CALENDAR_CLIENT_SECRET.strip()
            if cal_id and cal_secret:
                return cal_id, cal_secret
            return self.GOOGLE_CLIENT_ID.strip(), self.GOOGLE_CLIENT_SECRET.strip()

        pairs = {
            "gmail": (self.GOOGLE_CLIENT_ID, self.GOOGLE_CLIENT_SECRET),
            "google_drive": (self.GOOGLE_CLIENT_ID, self.GOOGLE_CLIENT_SECRET),
            "outlook": (self.MICROSOFT_CLIENT_ID, self.MICROSOFT_CLIENT_SECRET),
            "slack": (self.SLACK_CLIENT_ID, self.SLACK_CLIENT_SECRET),
            "github": (self.GITHUB_CLIENT_ID, self.GITHUB_CLIENT_SECRET),
            "notion": (self.NOTION_CLIENT_ID, self.NOTION_CLIENT_SECRET),
            "linkedin": (self.LINKEDIN_CLIENT_ID, self.LINKEDIN_CLIENT_SECRET),
        }
        client_id, client_secret = pairs.get(provider, ("", ""))
        return client_id.strip(), client_secret.strip()

    def provider_configured(self, provider: str) -> bool:
        """Return whether OAuth client credentials exist for a provider."""
        client_id, client_secret = self.oauth_credentials(provider)
        return bool(client_id and client_secret)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Return cached application settings and ensure directories exist."""
    app_settings = AppSettings()
    app_settings.ensure_directories()
    return app_settings


settings = get_settings()


def configure_llama_index() -> None:
    """Configure LlamaIndex global LLM, embedding model, and chunking settings."""
    settings.validate_api_key()

    if settings.active_ai_provider == "ollama":
        from backend.ai_provider import OllamaChatLLM

        LlamaSettings.llm = OllamaChatLLM(
            base_url=settings.OLLAMA_BASE_URL,
            model=settings.active_chat_model,
            temperature=settings.OLLAMA_TEMPERATURE,
        )
    else:
        from backend.ai_provider import GeminiChatLLM

        LlamaSettings.llm = GeminiChatLLM(
            api_key=settings.GOOGLE_API_KEY,
            model=settings.GEMINI_MODEL,
            temperature=settings.GEMINI_TEMPERATURE,
        )

    # Keep embedding model aligned with pgvector column dimension (`EMBEDDING_DIM`).
    if int(settings.EMBEDDING_DIM) == 1024 or (
        settings.active_ai_provider == "ollama" and int(settings.EMBEDDING_DIM) != 3072
    ):
        from backend.ai_provider import OllamaEmbedding

        LlamaSettings.embed_model = OllamaEmbedding(
            base_url=settings.OLLAMA_BASE_URL,
            model_name=settings.OLLAMA_EMBED_MODEL.strip() or "qwen3-embedding:0.6b",
        )
    else:
        from backend.ai_provider import GeminiEmbedding

        LlamaSettings.embed_model = GeminiEmbedding(
            api_key=settings.GOOGLE_API_KEY,
            model_name=settings.GEMINI_EMBEDDING_MODEL,
            output_dim=int(settings.EMBEDDING_DIM),
        )

    LlamaSettings.chunk_size = settings.CHUNK_SIZE
    LlamaSettings.chunk_overlap = settings.CHUNK_OVERLAP
    LlamaSettings.node_parser = SentenceSplitter(
        chunk_size=settings.CHUNK_SIZE,
        chunk_overlap=settings.CHUNK_OVERLAP,
    )


def set_runtime_ai_provider(provider: str) -> str:
    """Switch active chat/evaluation AI provider (`ollama` or `gemini`) at runtime and persist to `.env`."""
    norm = (provider or "").strip().lower()
    if norm not in {"ollama", "gemini"}:
        raise ValueError("Unsupported AI provider. Choose 'ollama' or 'gemini'.")
    if norm == "gemini":
        key = settings.GOOGLE_API_KEY.strip()
        if not key or key == "your_google_api_key_here":
            raise ValueError("GOOGLE_API_KEY is not configured in .env.")
    else:
        if not settings.OLLAMA_BASE_URL.strip() or not settings.OLLAMA_CHAT_MODEL.strip():
            raise ValueError("OLLAMA_BASE_URL and OLLAMA_CHAT_MODEL must be set in .env.")

    settings.AI_PROVIDER = norm
    env_path = BASE_DIR / ".env"
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
        updated = False
        new_lines: list[str] = []
        for line in lines:
            if line.split("=", 1)[0].strip() == "AI_PROVIDER":
                new_lines.append(f"AI_PROVIDER={norm}")
                updated = True
            else:
                new_lines.append(line)
        if not updated:
            new_lines.insert(0, f"AI_PROVIDER={norm}")
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    configure_llama_index()
    return norm
