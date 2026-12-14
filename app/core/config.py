import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",  # Ignore extra environment variables
    )

    # CORS Configuration
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",  # React dev server
        "http://localhost:2000",  # Your custom frontend port
        "http://127.0.0.1:3000",
        "http://127.0.0.1:2000",
    ]

    # Database
    DATABASE_URL: str

    # Environment
    ENVIRONMENT: str
    DEBUG: bool

    # Security
    SECRET_KEY: str

    # API Configuration
    API_V1_PREFIX: str
    PROJECT_NAME: str

    # Logging Configuration
    ENABLE_PERFORMANCE_LOGGING: bool

    # Sentry Configuration (Error Logging)
    SENTRY_DSN: str

    # Development User ID (for mocking authentication in seeds/tests)
    MOCK_USER_ID: str

    # AI Configuration
    AI_PROVIDER: str
    
    # OpenAI Configuration
    OPENAI_API_KEY: str
    OPENAI_MODEL: str
    OPENAI_TEMPERATURE: float
    OPENAI_MAX_TOKENS: int
    
    # Ollama Configuration
    OLLAMA_BASE_URL: str
    OLLAMA_MODEL: str
    OLLAMA_TIMEOUT: int

    # Imports ask the AI for each row's vendor and category. Off: only the
    # user's own vendor rules suggest anything.
    CLASSIFICATION_AI_ENABLED: bool = True
    # The model that classifies import rows (OpenAI only). Empty: the
    # provider's OPENAI_MODEL.
    CLASSIFICATION_AI_MODEL: str = "gpt-5.4-mini"
    # How hard a reasoning model thinks before answering ("low", "medium",
    # ...). Empty: the model's default (set it empty for a model that doesn't
    # reason). "medium" lets gpt-5.4-mini tell similar rows of the same payee
    # from rows of others (ADR 016).
    CLASSIFICATION_REASONING_EFFORT: str = "medium"
    # Embeds saved transactions, to give the AI the user's most similar ones
    # with each row (OpenAI only). Empty: no similar rows are looked up.
    CLASSIFICATION_EMBEDDING_MODEL: str = "text-embedding-3-small"

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.ENVIRONMENT.lower() == "production"

    @property
    def is_development(self) -> bool:
        """Check if running in development environment."""
        return self.ENVIRONMENT.lower() == "development"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    @property
    def classification_ai_model(self) -> Optional[str]:
        if self.AI_PROVIDER.lower() != "openai":
            return None
        return self.CLASSIFICATION_AI_MODEL or None

    @property
    def classification_reasoning_effort(self) -> Optional[str]:
        return self.CLASSIFICATION_REASONING_EFFORT or None

    @property
    def classification_embedding_model(self) -> Optional[str]:
        if self.AI_PROVIDER.lower() != "openai":
            return None
        return self.CLASSIFICATION_EMBEDDING_MODEL or None

    def get_ai_config(self) -> Dict[str, Any]:
        """Get AI configuration for the current provider"""
        if self.AI_PROVIDER.lower() == "openai":
            return {
                "provider": "openai",
                "api_key": self.OPENAI_API_KEY,
                "model": self.OPENAI_MODEL,
                "temperature": self.OPENAI_TEMPERATURE,
                "max_tokens": self.OPENAI_MAX_TOKENS
            }
        elif self.AI_PROVIDER.lower() == "ollama":
            return {
                "provider": "ollama",
                "base_url": self.OLLAMA_BASE_URL,
                "model": self.OLLAMA_MODEL,
                "timeout": self.OLLAMA_TIMEOUT
            }
        else:
            raise ValueError(f"Unsupported AI provider: {self.AI_PROVIDER}")

    def get_openai_config(self) -> Dict[str, Any]:
        """Get OpenAI configuration specifically"""
        return {
            "provider": "openai",
            "api_key": self.OPENAI_API_KEY,
            "model": self.OPENAI_MODEL,
            "temperature": self.OPENAI_TEMPERATURE,
            "max_tokens": self.OPENAI_MAX_TOKENS
        }

    def get_ollama_config(self) -> Dict[str, Any]:
        """Get Ollama configuration specifically"""
        return {
            "provider": "ollama",
            "base_url": self.OLLAMA_BASE_URL,
            "model": self.OLLAMA_MODEL,
            "timeout": self.OLLAMA_TIMEOUT
        }


@lru_cache
def get_settings() -> Settings:
    """
    Get cached Settings instance.

    Uses @lru_cache to ensure Settings is only instantiated once,
    preventing redundant .env file reads and validation.

    This is the recommended FastAPI pattern for settings management.
    """
    return Settings()
