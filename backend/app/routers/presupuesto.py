"""Presupuesto de personal: verlo contra lo liquidado, proponerlo desde lo real, ajustarlo y aprobarlo (ver app/presupuesto.py).

GET  /api/presupuesto/personal?ejercicio=2027      presupuesto contra lo real por sucursal y mes
POST /api/presupuesto/personal/proponer            {ejercicio, aumentos: {"AAAA-MM": %}, base?: "AAAA-MM"}  (RRHH, Dirección)
POST /api/presupuesto/personal/celda               {ejercicio, periodo, sucursal_id, personas?, costo?}       (RRHH, Dirección)
POST /api/presupuesto/personal/aprobar             {ejercicio}  (Dirección)
POST /api/presupuesto/personal/reabrir             {ejercicio, motivo}  (Dirección)
"""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import presupuesto as PP
from ..db import get_db
from ..models import Parametro, Usuario
from ..params import get_param
from ..security import auditar, ip_de, requiere

router = APIRouter(prefix="/api/presupuesto", tags=["presupuesto"])


def _todo(db: Session) -> dict:
    return json.loads(json.dumps(get_param(db, PP.CLAVE) or {}))  # copia: el JSON se modifica entero


def _guardar(db: Session, todo: dict) -> None:
    p = db.get(Parametro, PP.CLAVE)
    p.valor, p.actualizado = todo, datetime.now(timezone.utc)
    flag_modified(p, "valor")


def _ej(ejercicio: int | None) -> int:
    ej = ejercicio or PP.ejercicio_de(datetime.now(timezone.utc).strftime("%Y-%m"))
    if not 2020 <= ej <= 2100:
        raise HTTPException(422, "Ejercicio fuera de rango.")
    return ej


def _abierto(todo: dict, ej: int) -> dict:
    P = todo.get(str(ej))
    if P and P.get("estado") == "aprobado":
        raise HTTPException(409, "El presupuesto está aprobado por la Dirección: para cambiarlo, la Dirección tiene que reabrirlo.")
    return P or {}


@router.get("/personal")
def ver(ejercicio: int | None = None, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")), db: Session = Depends(get_db)):
    ej = _ej(ejercicio)
    vis = None if u.rol in ("rrhh", "direccion", "admin") else {int(s) for s in (u.sucursales_gerencia or [])}
    v = PP.vista(db, ej, _todo(db).get(str(ej)), vis)
    v["puede_editar"] = u.rol in ("rrhh", "direccion", "admin") and v["estado"] != "aprobado"
    v["puede_aprobar"] = u.rol in ("direccion", "admin")
    return v


class Propuesta(BaseModel):
    ejercicio: int
    aumentos: dict[str, float] = Field(default_factory=dict)
    base: str | None = None


@router.post("/personal/proponer")
def proponer(b: Propuesta, request: Request, u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    ej = _ej(b.ejercicio)
    todo = _todo(db)
    _abierto(todo, ej)
    meses = PP.meses_ejercicio(ej)
    malos = [k for k, v in b.aumentos.items() if k not in meses or not -50 <= v <= 100]
    if malos:
        raise HTTPException(422, f"Aumentos fuera del ejercicio o fuera de rango: {', '.join(malos)}.")
    try:
        P = PP.proponer(db, ej, b.aumentos, b.base)
    except ValueError as e:
        raise HTTPException(409, str(e))
    s = PP.sello(u)
    P.update(propuesto_por=s["por"], propuesto_ts=s["ts"])
    todo[str(ej)] = P
    _guardar(db, todo)
    auditar(db, u, "proponer_presupuesto_personal", "parametro", PP.CLAVE,
            despues={"ejercicio": ej, "base": P["base"], "aumentos": P["aumentos"]}, ip=ip_de(request))
    db.commit()
    return ver(ej, u, db)


class Celda(BaseModel):
    ejercicio: int
    periodo: str
    sucursal_id: int
    personas: int | None = Field(default=None, ge=0, le=10000)
    costo: float | None = Field(default=None, ge=0)


@router.post("/personal/celda")
def celda(b: Celda, request: Request, u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    ej = _ej(b.ejercicio)
    if b.periodo not in PP.meses_ejercicio(ej):
        raise HTTPException(422, "El mes no es del ejercicio.")
    todo = _todo(db)
    P = _abierto(todo, ej)
    if not P:
        P = {"estado": "borrador", "celdas": {}}
    C = P.setdefault("celdas", {}).setdefault(b.periodo, {})
    antes = dict(C.get(str(b.sucursal_id)) or {})
    nuevo = dict(antes)
    if b.personas is not None:
        nuevo["personas"] = b.personas
    if b.costo is not None:
        nuevo["costo"] = PP.decimal_ok(b.costo)
    C[str(b.sucursal_id)] = nuevo
    todo[str(ej)] = P
    _guardar(db, todo)
    auditar(db, u, "ajustar_presupuesto_personal", "parametro", PP.CLAVE, antes={"periodo": b.periodo, "sucursal": b.sucursal_id, **antes},
            despues={"periodo": b.periodo, "sucursal": b.sucursal_id, **nuevo}, ip=ip_de(request))
    db.commit()
    return ver(ej, u, db)


class Decision(BaseModel):
    ejercicio: int
    motivo: str = ""


@router.post("/personal/aprobar")
def aprobar(b: Decision, request: Request, u: Usuario = Depends(requiere("direccion")), db: Session = Depends(get_db)):
    ej = _ej(b.ejercicio)
    todo = _todo(db)
    P = _abierto(todo, ej)
    if not P.get("celdas"):
        raise HTTPException(409, "No hay presupuesto para aprobar: primero RRHH tiene que proponerlo.")
    s = PP.sello(u)
    P.update(estado="aprobado", aprobado_por=s["por"], aprobado_ts=s["ts"])
    todo[str(ej)] = P
    _guardar(db, todo)
    auditar(db, u, "aprobar_presupuesto_personal", "parametro", PP.CLAVE, despues={"ejercicio": ej}, ip=ip_de(request))
    db.commit()
    return ver(ej, u, db)


@router.post("/personal/reabrir")
def reabrir(b: Decision, request: Request, u: Usuario = Depends(requiere("direccion")), db: Session = Depends(get_db)):
    ej = _ej(b.ejercicio)
    todo = _todo(db)
    P = todo.get(str(ej))
    if not P or P.get("estado") != "aprobado":
        raise HTTPException(409, "El presupuesto no está aprobado.")
    if len(b.motivo.strip()) < 5:
        raise HTTPException(422, "Contá por qué se reabre.")
    P.update(estado="borrador", aprobado_por=None, aprobado_ts=None)
    todo[str(ej)] = P
    _guardar(db, todo)
    auditar(db, u, "reabrir_presupuesto_personal", "parametro", PP.CLAVE, despues={"ejercicio": ej, "motivo": b.motivo[:300]},
            ip=ip_de(request))
    db.commit()
    return ver(ej, u, db)
