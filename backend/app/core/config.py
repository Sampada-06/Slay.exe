from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    database_url: str = f"sqlite:///{(PROJECT_ROOT / 'complain_solver.db').as_posix()}"
    jwt_secret: str = "dev-insecure-secret-change-in-env"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    seed_citizen_password: str = ""
    seed_officer_password: str = ""
    seed_admin_password: str = ""

    # Central LLM Manager
    llm_primary: str = "gemini:gemini-2.5-flash"
    llm_secondary: str = "groq:openai/gpt-oss-20b"
    llm_tertiary: str = "openrouter:google/gemini-2.0-flash-001"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    openrouter_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    llm_cache: bool = True
    llm_cache_dir: str = str(PROJECT_ROOT / ".llm_cache")
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2

    # Vector store
    chroma_dir: str = str(PROJECT_ROOT / "data" / "chroma")
    embedding_model: str = "gemini:gemini-embedding-001"
    auto_build_vector_store: bool = False

    # Langfuse
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"
    langfuse_project_id: str = ""

    # Webhooks
    webhook_url: str = "http://localhost:8000/api/webhooks/mock-receiver"

    # Firebase Phone Auth (public project ID for ID token verification)
    firebase_project_id: str = "compliance-24381"

    # Gmail SMTP (optional — falls back to SENT_MOCK when blank)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_name: str = "Complain Solver"

    # Meta WhatsApp Cloud API (optional — falls back to SENT_MOCK when blank)
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_graph_version: str = "v21.0"
    whatsapp_default_country_code: str = "91"

    # Twilio WhatsApp Sandbox (optional — alternative to Meta Cloud API, works over HTTPS)
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = "whatsapp:+14155238886"

    # CORS (comma-separated origins, e.g. https://your-app.vercel.app)
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_dev(self) -> bool:
        return self.app_env.lower() in {"dev", "development", "local"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
