"""Autenticación, roles, auditoría encadenada, cifrado y firma."""
import base64
import hashlib
import json
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
import pyotp
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Auditoria, Empleado, Usuario

# ---------------------------------------------------------------- contraseñas

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def validar_fortaleza(password: str) -> None:
    if len(password) < 10 or password.isdigit() or password.isalpha() or password.lower() == password:
        raise HTTPException(400, "La clave debe tener al menos 10 caracteres, con mayúsculas, minúsculas y números.")


# ---------------------------------------------------------------- tokens

def crear_token(usuario: Usuario, mfa_ok: bool) -> str:
    payload = {
        "sub": str(usuario.id),
        "rol": usuario.rol,
        "mfa": mfa_ok,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


ROLES_CON_MFA = {"rrhh", "direccion", "admin"}


def acceso_vencido(usuario: Usuario) -> bool:
    """Usuarios con fecha de «acceso hasta» (consultores, auditores): pasado ese día no entran más."""
    if not usuario.vence:
        return False
    from datetime import date as _date
    hoy = datetime.now(timezone(timedelta(hours=settings.tz_offset_hours))).date()
    return hoy > (usuario.vence if isinstance(usuario.vence, _date) else _date.fromisoformat(str(usuario.vence)))

_bearer = HTTPBearer(auto_error=False)


def usuario_actual(
    request: Request,
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Usuario:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesión requerida")
    try:
        data = jwt.decode(cred.credentials, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesión vencida o inválida")
    usuario = db.get(Usuario, int(data["sub"]))
    if usuario is None or not usuario.activo:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario inactivo")
    if acceso_vencido(usuario):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "El acceso de este usuario venció")
    if usuario.totp_activo and not data.get("mfa"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Falta el segundo factor")
    request.state.usuario = usuario
    return usuario


def requiere(*roles: str):
    def dep(usuario: Usuario = Depends(usuario_actual)) -> Usuario:
        permitidos = set(roles) | ({"gerente"} if "jefe" in roles else set())  # un gerente puede lo que un jefe
        if usuario.rol not in permitidos and usuario.rol != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "No tiene permiso para esta acción")
        return usuario
    return dep


def empleado_de(usuario: Usuario) -> Empleado:
    if usuario.empleado is None:
        raise HTTPException(400, "El usuario no está vinculado a un legajo")
    return usuario.empleado


def ids_a_cargo(db: Session, usuario: Usuario) -> set[int] | None:
    """Empleados que el usuario puede ver. None = todos."""
    if usuario.rol in ("rrhh", "direccion", "admin"):
        return None
    visibles: set[int] = set()
    if usuario.rol == "gerente" and usuario.sucursales_gerencia:
        visibles.update(db.scalars(select(Empleado.id).where(Empleado.sucursal_id.in_(usuario.sucursales_gerencia))))
    if usuario.empleado_id is None:
        return visibles
    visibles.add(usuario.empleado_id)
    if usuario.rol in ("jefe", "gerente"):
        frontera = [usuario.empleado_id]
        while frontera:  # jefatura directa e indirecta
            hijos = db.scalars(select(Empleado.id).where(Empleado.jefe_id.in_(frontera))).all()
            frontera = [h for h in hijos if h not in visibles]
            visibles.update(frontera)
    return visibles


def verificar_acceso_empleado(db: Session, usuario: Usuario, empleado_id: int) -> None:
    visibles = ids_a_cargo(db, usuario)
    if visibles is not None and empleado_id not in visibles:
        raise HTTPException(403, "No tiene acceso a este legajo")


def verificar_totp(usuario: Usuario, codigo: str | None) -> bool:
    if not usuario.totp_secret or not codigo:
        return False
    return pyotp.TOTP(usuario.totp_secret).verify(codigo, valid_window=1)


# ---------------------------------------------------------------- límite de intentos

_intentos: dict[str, deque] = defaultdict(deque)


def limitar(clave: str, maximo: int = 10, ventana_s: int = 60) -> None:
    ahora = time.monotonic()
    cola = _intentos[clave]
    while cola and ahora - cola[0] > ventana_s:
        cola.popleft()
    if len(cola) >= maximo:
        raise HTTPException(429, "Demasiados intentos. Espere un minuto.")
    cola.append(ahora)


# ---------------------------------------------------------------- auditoría encadenada

def _serial(v):
    if isinstance(v, (datetime,)):
        return v.isoformat()
    return str(v)


def auditar(db: Session, usuario: Usuario | None, accion: str, entidad: str, entidad_id="",
            antes: dict | None = None, despues: dict | None = None, ip: str = "") -> None:
    ultimo = db.scalars(select(Auditoria).order_by(Auditoria.id.desc()).limit(1)).first()
    hash_prev = ultimo.hash if ultimo else ""
    antes_j = json.loads(json.dumps(antes, default=_serial)) if antes is not None else None
    despues_j = json.loads(json.dumps(despues, default=_serial)) if despues is not None else None
    cuerpo = json.dumps([hash_prev, usuario.id if usuario else None, accion, entidad, str(entidad_id),
                         antes_j, despues_j], sort_keys=True, default=_serial)
    registro = Auditoria(usuario_id=usuario.id if usuario else None, accion=accion, entidad=entidad,
                         entidad_id=str(entidad_id), antes=antes_j, despues=despues_j, ip=ip,
                         hash_prev=hash_prev, hash=hashlib.sha256(cuerpo.encode()).hexdigest())
    db.add(registro)
    db.flush()  # el próximo registro de la misma transacción tiene que ver a éste para encadenar


def verificar_cadena_auditoria(db: Session) -> tuple[bool, int | None]:
    prev = ""
    for reg in db.scalars(select(Auditoria).order_by(Auditoria.id)):
        cuerpo = json.dumps([prev, reg.usuario_id, reg.accion, reg.entidad, reg.entidad_id, reg.antes,
                             reg.despues], sort_keys=True, default=_serial)
        if reg.hash_prev != prev or reg.hash != hashlib.sha256(cuerpo.encode()).hexdigest():
            return False, reg.id
        prev = reg.hash
    return True, None


def a_dict(obj, campos: list[str]) -> dict:
    return {c: getattr(obj, c) for c in campos}


def ip_de(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else ""))[:64]


# ---------------------------------------------------------------- cifrado de archivos

def _fernet() -> Fernet:
    key = settings.fernet_key
    if not key:
        derivada = hashlib.sha256(("fernet:" + settings.secret_key).encode()).digest()
        key = base64.urlsafe_b64encode(derivada).decode()
    return Fernet(key.encode())


def cifrar(data: bytes) -> bytes:
    return _fernet().encrypt(data)


def descifrar(data: bytes) -> bytes:
    return _fernet().decrypt(data)


# ---------------------------------------------------------------- firma del empleador

def _clave_privada():
    ruta = settings.signing_key_path
    if not ruta.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        clave = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        ruta.write_bytes(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
        ruta.chmod(0o600)
    return serialization.load_pem_private_key(ruta.read_bytes(), password=None)


def firmar(datos: bytes) -> str:
    firma = _clave_privada().sign(datos, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                     salt_length=padding.PSS.MAX_LENGTH), hashes.SHA256())
    return base64.b64encode(firma).decode()


def verificar_firma(datos: bytes, firma_b64: str) -> bool:
    try:
        _clave_privada().public_key().verify(base64.b64decode(firma_b64), datos,
                                             padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                         salt_length=padding.PSS.MAX_LENGTH), hashes.SHA256())
        return True
    except Exception:
        return False


def clave_publica_pem() -> str:
    return _clave_privada().public_key().public_bytes(serialization.Encoding.PEM,
                                                      serialization.PublicFormat.SubjectPublicKeyInfo).decode()
