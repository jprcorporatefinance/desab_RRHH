"""RRHH DESAB — API."""
import logging
import threading
import time as _time
from datetime import datetime, timedelta

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import models  # noqa: F401  (registra las tablas)
from .asistencia import TZ, procesar_dia
from .config import settings
from .db import Base, SessionLocal, engine
from .params import asegurar_parametros
from .routers import (asistencia, auth, comunicacion, desempeno, integraciones, liquidaciones, novedades, personal,
                      reuniones, tablero, presupuesto, suite)

log = logging.getLogger("rrhh")
VERSION = "1.1.0"
app = FastAPI(title="RRHH DESAB", version=VERSION, docs_url="/api/docs", openapi_url="/api/openapi.json")

if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def cabeceras_seguridad(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(Exception)
async def error_general(request: Request, exc: Exception):
    log.exception("Error no controlado en %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Error interno. Quedó registrado para revisión."})


for r in (auth, personal, asistencia, novedades, liquidaciones, tablero, desempeno, integraciones, reuniones, comunicacion,
          presupuesto, suite):
    app.include_router(r.router)


@app.get("/api/salud")
def salud():
    return {"ok": True, "version": VERSION, "hora": datetime.now(TZ).isoformat()}


@app.get("/api/config-publica")
def config_publica():
    """Datos no sensibles que necesita la app (servidor de videollamadas)."""
    import os
    return {"jitsi_url": os.getenv("JITSI_URL", "https://meet.jit.si")}


def _proceso_nocturno():
    """Cada noche procesa la asistencia del día: horas, ausencias, tardanzas, extras y feriados trabajados."""
    hh, mm = map(int, settings.proceso_nocturno.split(":"))
    ultimo = None
    while True:
        ahora = datetime.now(TZ)
        if (ahora.hour, ahora.minute) >= (hh, mm) and ultimo != ahora.date():
            db = SessionLocal()
            try:
                procesar_dia(db, ahora.date())
                procesar_dia(db, ahora.date() - timedelta(days=1))  # repasa el día anterior (salidas tardías)
                db.commit()
                if ahora.day == 2:  # informe del mes anterior para la Dirección
                    from .informes import enviar_informe
                    try:
                        enviar_informe(db, (ahora.date().replace(day=1) - timedelta(days=1)).strftime("%Y-%m"))
                    except Exception:
                        log.exception("No se pudo enviar el informe mensual")
                ultimo = ahora.date()
                log.info("Asistencia procesada %s", ahora.date())
            except Exception:
                db.rollback()
                log.exception("Falló el proceso nocturno de asistencia")
            finally:
                db.close()
        _time.sleep(60)


@app.on_event("startup")
def inicio():
    if not settings.database_url.startswith("sqlite") and settings.secret_key.startswith("cambiar-esta-clave"):
        raise RuntimeError("Falta SECRET_KEY en el .env: sin ella las sesiones y los archivos cifrados no son seguros.")
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        asegurar_parametros(db)
    finally:
        db.close()
    if settings.habilitar_scheduler:
        threading.Thread(target=_proceso_nocturno, daemon=True, name="proceso-nocturno").start()


# ---------------------------------------------------------------- frontend (instalación sin Docker/nginx)
_FRONT = __import__("pathlib").Path(__import__("os").getenv("FRONTEND_DIR", "")) if __import__("os").getenv("FRONTEND_DIR") else None
if _FRONT and _FRONT.is_dir():
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=_FRONT / "assets"), name="assets")

    @app.get("/{ruta:path}", include_in_schema=False)
    def spa(ruta: str):
        if ruta.startswith("api/") or ruta == "api":
            return JSONResponse(status_code=404, content={"detail": "Ruta de la API inexistente"})
        archivo = (_FRONT / ruta).resolve()
        if ruta and archivo.is_file() and _FRONT.resolve() in archivo.parents:
            return FileResponse(archivo)
        return FileResponse(_FRONT / "index.html")
