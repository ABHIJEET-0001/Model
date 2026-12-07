from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Render Secret Files are mounted under /etc/secrets. Environment
        # variables still take precedence over both local and mounted files.
        env_file=(".env", "/etc/secrets/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True
    )

    PROJECT_NAME: str = "Fuelflux"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    ENABLE_DEV_SEED: bool = True

    def is_production(self) -> bool:
        return (self.ENVIRONMENT or "").strip().lower() in {"production", "prod"}

    def is_dev_seeding_enabled(self) -> bool:
        """Demo accounts and sample records may only be seeded in explicit non-production dev envs."""
        env = (self.ENVIRONMENT or "").strip().lower()
        return env in {"development", "dev", "local"} and bool(self.ENABLE_DEV_SEED)

    # MongoDB Atlas
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "fuelflux"

    # Security
    SECRET_KEY: str = "change-this-secret-in-your-environment"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080

    # Azure (keep optional)
    AZURE_IOT_HUB_CONNECTION_STRING: Optional[str] = None

    # Razorpay
    RAZORPAY_KEY_ID: Optional[str] = None
    RAZORPAY_KEY_SECRET: Optional[str] = None
    RAZORPAY_WEBHOOK_SECRET: Optional[str] = None
    RAZORPAYX_ACCOUNT_NUMBER: Optional[str] = None
    SMTP_HOST: Optional[str] = None
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_EMAIL: Optional[str] = None
    PRIVATE_STOCK_REGISTER_DIR: Optional[str] = None


    # Google Authentication
    GOOGLE_CLIENT_ID: Optional[str] = None

    # Payment Simulation Guard & Hydrotesting Integration
    ALLOW_MOCK_PAYMENTS: bool = True
    HYDROTEST_SERVICE_URL: Optional[str] = None
    LIVE_SCAN_URL: str = "http://127.0.0.1:5050"
    # Retain the implementation, but block Hydrotesting & Safety until launch.
    HYDROTESTING_LAUNCHED: bool = False

    # AI Copilot Configuration (Backend-only secrets; never expose to frontend)
    AI_PROVIDER: str = "auto"  # auto | gemini | openai | grounded
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_MODEL: str = "gemini-2.5-flash"
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    AI_TIMEOUT_SECONDS: float = 20.0
    COPILOT_RATE_LIMIT_PER_MIN: int = 20

    # Extra comma-separated CORS origins (e.g., for Ngrok frontend origins during dev/testing)
    CORS_ORIGINS: Optional[str] = None

    # Employee Geofence & ML Monitoring Microservice
    MONITORING_SERVICE_URL: str = "http://127.0.0.1:8000"
    MONITORING_TIMEOUT_SECONDS: float = 3.0

    def validate_production_security(self) -> list[str]:
        """Return security configuration issues when ENVIRONMENT is production."""
        if not self.is_production():
            return []

        issues: list[str] = []
        default_secrets = {
            "",
            "change-this-secret-in-your-environment",
            "generate-a-long-random-secret-for-this-environment",
        }
        if (self.SECRET_KEY or "").strip() in default_secrets or len((self.SECRET_KEY or "").strip()) < 32:
            issues.append("SECRET_KEY must be replaced with a cryptographically random secret (>=32 chars)")
        if self.ALLOW_MOCK_PAYMENTS:
            issues.append("ALLOW_MOCK_PAYMENTS must be false in production")
        if self.ENABLE_DEV_SEED:
            issues.append("ENABLE_DEV_SEED must be false in production")
        if "localhost" in (self.MONGODB_URL or "") or "127.0.0.1" in (self.MONGODB_URL or ""):
            issues.append("MONGODB_URL must point to a managed MongoDB replica set (e.g. mongodb+srv://)")
        if not self.RAZORPAY_KEY_ID or not self.RAZORPAY_KEY_SECRET:
            issues.append("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET must be configured in production")
        if not self.RAZORPAY_WEBHOOK_SECRET:
            issues.append("RAZORPAY_WEBHOOK_SECRET must be configured in production")
        if not all((self.SMTP_HOST, self.SMTP_USER, self.SMTP_PASSWORD, self.SMTP_FROM_EMAIL)):
            issues.append("SMTP_HOST, SMTP_USER, SMTP_PASSWORD, and SMTP_FROM_EMAIL are required in production")
        if not self.PRIVATE_STOCK_REGISTER_DIR or not Path(self.PRIVATE_STOCK_REGISTER_DIR).is_absolute():
            issues.append("PRIVATE_STOCK_REGISTER_DIR must be an absolute path on persistent private storage")
        origins = [origin.strip() for origin in (self.CORS_ORIGINS or "").split(",") if origin.strip()]
        if not origins:
            issues.append("CORS_ORIGINS must list the exact production frontend origins")
        else:
            for origin in origins:
                try:
                    parsed_origin = urlsplit(origin)
                    invalid_origin = (
                        parsed_origin.scheme != "https"
                        or not parsed_origin.netloc
                        or "*" in parsed_origin.netloc
                        or parsed_origin.username is not None
                        or parsed_origin.password is not None
                        or parsed_origin.path not in ("", "/")
                        or bool(parsed_origin.query)
                        or bool(parsed_origin.fragment)
                    )
                    parsed_origin.port
                except ValueError:
                    invalid_origin = True
                if invalid_origin:
                    issues.append(
                        "CORS_ORIGINS must contain only exact HTTPS origins without paths or wildcards"
                    )
                    break
        return issues


settings = Settings()
