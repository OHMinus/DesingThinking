import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


@dataclass
class AppConfig:
    """Application configuration loaded from environment variables."""

    data_backend: str = os.getenv("DATA_BACKEND", "auto").strip().lower()
    ai_backend: str = os.getenv("AI_BACKEND", "auto").strip().lower()

    flask_secret_key: str = os.getenv("FLASK_SECRET_KEY", "dev-secret-key-design-thinking")
    port: int = _env_int("PORT", 8080)

    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "").strip()
    use_vertexai: bool = _env_bool("GOOGLE_GENAI_USE_VERTEXAI", False)
    gcp_project: str = os.getenv("GOOGLE_CLOUD_PROJECT", "").strip()
    gcp_location: str = os.getenv("GOOGLE_CLOUD_LOCATION", "asia-northeast1").strip()

    # Legacy single-model fallback + per-role granular models
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.6-flash").strip()
    model_student_persona: str = os.getenv("MODEL_STUDENT_PERSONA", "gemini-3.5-flash-lite").strip()
    model_extractor: str = os.getenv("MODEL_EXTRACTOR", "gemini-3.5-flash-lite").strip()
    model_proxy_exam: str = os.getenv("MODEL_PROXY_EXAM", "gemini-3.5-flash-lite").strip()
    model_report_coach: str = os.getenv("MODEL_REPORT_COACH", "gemini-3.5-flash-lite").strip()

    model_grader: str = os.getenv("MODEL_GRADER", os.getenv("GEMINI_MODEL", "gemini-3.6-flash")).strip()
    model_auditor: str = os.getenv("MODEL_AUDITOR", os.getenv("GEMINI_MODEL", "gemini-3.6-flash")).strip()
    model_socrates: str = os.getenv("MODEL_SOCRATES", os.getenv("GEMINI_MODEL", "gemini-3.6-flash")).strip()
    model_report_eval: str = os.getenv("MODEL_REPORT_EVAL", os.getenv("GEMINI_MODEL", "gemini-3.6-flash")).strip()

    gemini_embedding_model: str = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001").strip()
    embedding_dim: int = _env_int("EMBEDDING_DIM", 768)

    # Background knowledge levels
    student_knowledge_level: str = os.getenv("STUDENT_KNOWLEDGE_LEVEL", "zero").strip().lower()
    grader_knowledge_level: str = os.getenv("GRADER_KNOWLEDGE_LEVEL", "expert").strip().lower()

    # Cost-saving controls
    student_disable_thinking: bool = _env_bool("STUDENT_DISABLE_THINKING", True)
    max_history_turns: int = _env_int("MAX_HISTORY_TURNS", 12)
    enable_embedding_cache: bool = _env_bool("ENABLE_EMBEDDING_CACHE", True)
    batch_proxy_exam: bool = _env_bool("BATCH_PROXY_EXAM", True)
    failsafe_audit_mode: str = os.getenv("FAILSAFE_AUDIT_MODE", "smart").strip().lower()
    max_output_tokens_student: int = _env_int("MAX_OUTPUT_TOKENS_STUDENT", 300)
    max_output_tokens_grader: int = _env_int("MAX_OUTPUT_TOKENS_GRADER", 1200)

    # Academic integrity / controlled environment
    forbid_copy_paste: bool = _env_bool("FORBID_COPY_PASTE", True)

    firebase_credentials_path: str = os.getenv("FIREBASE_CREDENTIALS_PATH", "").strip()
    firebase_project_id: str = os.getenv("FIREBASE_PROJECT_ID", "").strip()
    google_application_credentials: str = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()

    local_db_path: str = os.getenv("LOCAL_DB_PATH", "instance/prototype.db").strip()

    def resolved_data_backend(self) -> str:
        if self.data_backend in {"firestore", "local"}:
            return self.data_backend
        if self.firebase_credentials_path or self.google_application_credentials:
            return "firestore"
        return "local"

    def resolved_ai_backend(self) -> str:
        if self.ai_backend in {"gemini", "mock"}:
            return self.ai_backend
        if self.gemini_api_key or (self.use_vertexai and self.gcp_project):
            return "gemini"
        return "mock"
