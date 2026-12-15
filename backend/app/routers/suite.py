"""Datos para las otras apps de la suite DESAB, por la red interna (15/12/2026).

GET /api/suite/personal?ejercicio=2027   presupuesto de personal contra lo liquidado, por sucursal y mes (ver app/presupuesto.py)

Lo lee la plataforma de la Dirección directo de rrhh-api:8000 con el encabezado X-Suite-Token = DESAB_SUITE_TOKEN. El nginx
público responde 404 en /api/suite/, y además se rechaza cualquier pedido que haya pasado por un proxy (X-Forwarded-For).
Sólo lectura: totales por sucursal y mes, sin datos de personas.
"""
import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from .. import presupuesto as PP
from ..config import settings
from ..db import get_db
from ..params import get_param

router = APIRouter(prefix="/api/suite", tags=["suite"])
log = logging.getLogger("rrhh.suite")


def _suite(request: Request, x_suite_token: str | None = Header(default=None)) -> None:
    if not settings.suite_token:
        raise HTTPException(503, "RRHH no comparte datos con la suite: falta DESAB_SUITE_TOKEN en el .env.")
    if request.headers.get("x-forwarded-for"):
        raise HTTPException(404, "No encontrado")
    if not x_suite_token or not hmac.compare_digest(x_suite_token, settings.suite_token):
        raise HTTPException(401, "Token de la suite inválido.")


@router.get("/personal", dependencies=[Depends(_suite)])
def personal(ejercicio: int, db: Session = Depends(get_db)):
    if not 2020 <= ejercicio <= 2100:
        raise HTTPException(422, "Ejercicio fuera de rango.")
    v = PP.vista(db, ejercicio, (get_param(db, PP.CLAVE) or {}).get(str(ejercicio)))
    log.info("suite: presupuesto de personal %s leído (%s sucursales)", ejercicio, len(v["sucursales"]))
    return v
