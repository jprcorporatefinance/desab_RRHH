"""Configuración por variables de entorno (ver .env.example)."""
import os
from pathlib import Path


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


class Settings:
    database_url: str = _env("DATABASE_URL", "sqlite:///./desab_rrhh.db")
    secret_key: str = _env("SECRET_KEY", "cambiar-esta-clave-en-produccion-" + "x" * 16)
    # Clave Fernet (base64 de 32 bytes) para cifrar certificados médicos en disco.
    fernet_key: str | None = _env("FERNET_KEY")
    storage_dir: Path = Path(_env("STORAGE_DIR", "./storage"))
    signing_key_path: Path = Path(_env("SIGNING_KEY_PATH", "./storage/keys/empleador_rsa.pem"))
    access_token_minutes: int = int(_env("ACCESS_TOKEN_MINUTES", "30"))
    public_base_url: str = _env("PUBLIC_BASE_URL", "https://rrhh.desab.local")

    empleador_cuit: str = _env("EMPLEADOR_CUIT", "30000000000")
    empleador_razon_social: str = _env("EMPLEADOR_RAZON_SOCIAL", "DESAB S.A.")
    empleador_domicilio: str = _env("EMPLEADOR_DOMICILIO", "Domicilio legal a completar")

    # Zona horaria operativa de DESAB (todas las sucursales están en UTC-3).
    tz_offset_hours: int = int(_env("TZ_OFFSET_HOURS", "-3"))

    # Procesamiento automático nocturno de asistencia (HH:MM hora local).
    proceso_nocturno: str = _env("PROCESO_NOCTURNO", "23:30")
    habilitar_scheduler: bool = _env("HABILITAR_SCHEDULER", "1") == "1"

    # Conexión opcional de sólo lectura a Clarion (MySQL) para traer el margen bruto.
    clarion_dsn: str | None = _env("CLARION_DSN")

    # Segundo factor obligatorio para RRHH, contable, Dirección y admin (desactivar sólo en pruebas).
    mfa_obligatorio: bool = _env("MFA_OBLIGATORIO", "1") == "1"

    # Token compartido con la plataforma de la Dirección (el mismo valor en el .env de las dos apps) para leer el presupuesto de
    # personal por la red interna de la suite (GET /api/suite/personal). Vacío = no se comparte nada.
    suite_token: str | None = _env("DESAB_SUITE_TOKEN")

    cors_origins: list[str] = (_env("CORS_ORIGINS", "") or "").split(",") if _env("CORS_ORIGINS") else []


settings = Settings()
settings.storage_dir.mkdir(parents=True, exist_ok=True)
