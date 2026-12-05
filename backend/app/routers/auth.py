from datetime import datetime, timedelta, timezone

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Dispositivo, Usuario
from ..security import (ROLES_CON_MFA, acceso_vencido, auditar, crear_token, ip_de, limitar, usuario_actual,
                        validar_fortaleza, verify_password, verificar_totp, hash_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str
    totp: str | None = None
    device_id: str | None = None
    device_desc: str | None = None


def perfil(u: Usuario) -> dict:
    e = u.empleado
    return {"id": u.id, "email": u.email, "nombre": u.nombre or (e.nombre_completo if e else u.email), "rol": u.rol,
            "vence": u.vence.isoformat() if u.vence else None, "totp_activo": u.totp_activo,
            "debe_cambiar_clave": u.debe_cambiar_clave, "mfa_requerido": u.rol in ROLES_CON_MFA and settings.mfa_obligatorio,
            "sucursal_kiosco_id": u.sucursal_kiosco_id,
            "empleado": None if e is None else {"id": e.id, "legajo": e.legajo, "nombre": e.nombre_completo,
                                                "sucursal_id": e.sucursal_id, "sucursal": e.sucursal.nombre}}


@router.post("/login")
def login(datos: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = ip_de(request)
    limitar(f"login:{ip}", maximo=15)
    u = db.scalars(select(Usuario).where(Usuario.email == datos.email.strip().lower())).first()
    ahora = datetime.now(timezone.utc)
    if u and u.bloqueado_hasta and (u.bloqueado_hasta if u.bloqueado_hasta.tzinfo else
                                    u.bloqueado_hasta.replace(tzinfo=timezone.utc)) > ahora:
        raise HTTPException(423, "Usuario bloqueado temporalmente por intentos fallidos. Pruebe en 15 minutos.")
    if not u or not u.activo or not verify_password(datos.password, u.password_hash):
        if u:
            u.intentos_fallidos += 1
            if u.intentos_fallidos >= 5:
                u.bloqueado_hasta, u.intentos_fallidos = ahora + timedelta(minutes=15), 0
            auditar(db, u, "login_fallido", "usuario", u.id, ip=ip)
            db.commit()
        raise HTTPException(401, "Usuario o clave incorrectos")
    if acceso_vencido(u):
        auditar(db, u, "login_vencido", "usuario", u.id, ip=ip)
        db.commit()
        raise HTTPException(403, "El acceso de este usuario venció. Pedile a RRHH que lo renueve.")
    if u.totp_activo:
        if not datos.totp:
            return {"requiere_totp": True}
        if not verificar_totp(u, datos.totp):
            raise HTTPException(401, "Código de verificación incorrecto")
    u.intentos_fallidos, u.bloqueado_hasta = 0, None
    if datos.device_id:
        disp = db.scalars(select(Dispositivo).where(Dispositivo.usuario_id == u.id,
                                                    Dispositivo.device_id == datos.device_id)).first()
        if disp is None:
            primero = db.scalar(select(Dispositivo.id).where(Dispositivo.usuario_id == u.id)) is None
            db.add(Dispositivo(usuario_id=u.id, device_id=datos.device_id[:64],
                               descripcion=(datos.device_desc or "")[:200], aprobado=primero))
    auditar(db, u, "login", "usuario", u.id, ip=ip)
    db.commit()
    return {"token": crear_token(u, mfa_ok=u.totp_activo), "usuario": perfil(u)}


@router.get("/yo")
def yo(u: Usuario = Depends(usuario_actual)):
    return perfil(u)


class ClaveIn(BaseModel):
    actual: str
    nueva: str


@router.post("/cambiar-clave")
def cambiar_clave(datos: ClaveIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if not verify_password(datos.actual, u.password_hash):
        raise HTTPException(400, "La clave actual no es correcta")
    validar_fortaleza(datos.nueva)
    u.password_hash, u.debe_cambiar_clave = hash_password(datos.nueva), False
    auditar(db, u, "cambio_clave", "usuario", u.id, ip=ip_de(request))
    db.commit()
    return {"ok": True}


@router.post("/totp/iniciar")
def totp_iniciar(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if u.totp_activo:
        raise HTTPException(400, "El segundo factor ya está activo")
    u.totp_secret = pyotp.random_base32()
    db.commit()
    uri = pyotp.TOTP(u.totp_secret).provisioning_uri(name=u.email, issuer_name="RRHH DESAB")
    return {"secreto": u.totp_secret, "uri": uri}


class TotpIn(BaseModel):
    codigo: str


@router.post("/totp/activar")
def totp_activar(datos: TotpIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if not verificar_totp(u, datos.codigo):
        raise HTTPException(400, "Código incorrecto")
    u.totp_activo = True
    auditar(db, u, "totp_activado", "usuario", u.id, ip=ip_de(request))
    db.commit()
    return {"token": crear_token(u, mfa_ok=True), "usuario": perfil(u)}
