import hashlib
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import TIPOS_NOVEDAD, Certificado, Empleado, Novedad, Usuario
from ..rrhh import advertencias_vacaciones, gantt_vacaciones, saldo_vacaciones
from ..security import (auditar, cifrar, descifrar, empleado_de, ids_a_cargo, ip_de, requiere, usuario_actual,
                        verificar_acceso_empleado)

router = APIRouter(prefix="/api/novedades", tags=["novedades"])

TIPOS_EMPLEADO = {"LIC_ENF", "LIC_VAC", "LIC_ESP", "HE50", "HE100", "OTRO"}
RANGO = {"LIC_ENF", "LIC_VAC", "LIC_ESP", "AUS_INJ"}
MIME_OK = {"application/pdf", "image/jpeg", "image/png", "image/heic", "image/webp"}


def nov_dict(n: Novedad) -> dict:
    return {"id": n.id, "empleado_id": n.empleado_id, "empleado": n.empleado.nombre_completo,
            "sucursal": n.empleado.sucursal.nombre, "tipo": n.tipo, "tipo_nombre": TIPOS_NOVEDAD.get(n.tipo, (n.tipo,))[0],
            "unidad": TIPOS_NOVEDAD.get(n.tipo, ("", ""))[1], "fecha": n.fecha.isoformat(),
            "fecha_hasta": n.fecha_hasta.isoformat() if n.fecha_hasta else None, "cantidad": str(n.cantidad),
            "importe": str(n.importe), "detalle": n.detalle, "origen": n.origen, "estado": n.estado,
            "motivo_rechazo": n.motivo_rechazo, "liquidada": n.liquidacion_id is not None,
            "creado": n.creado.isoformat() if n.creado else None}


@router.get("/tipos")
def tipos():
    return [{"codigo": k, "nombre": v[0], "unidad": v[1], "empleado_puede_cargar": k in TIPOS_EMPLEADO}
            for k, v in TIPOS_NOVEDAD.items()]


class NovedadIn(BaseModel):
    empleado_id: int | None = None
    tipo: str
    fecha: date
    fecha_hasta: date | None = None
    cantidad: Decimal = Decimal(0)
    importe: Decimal = Decimal(0)
    detalle: str = ""


def _partir_por_mes(desde: date, hasta: date) -> list[tuple[date, date]]:
    """Las licencias que cruzan de mes se guardan en tramos mensuales (cada mes se liquida lo suyo)."""
    tramos, ini = [], desde
    while ini <= hasta:
        sig = date(ini.year + (ini.month == 12), 1 if ini.month == 12 else ini.month + 1, 1)
        fin = min(hasta, sig - timedelta(days=1))
        tramos.append((ini, fin))
        ini = sig
    return tramos


@router.post("")
def crear(datos: NovedadIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if datos.tipo not in TIPOS_NOVEDAD:
        raise HTTPException(400, "Tipo de novedad inválido")
    if u.rol in ("empleado", "kiosco") or datos.empleado_id in (None, u.empleado_id):
        emp = empleado_de(u)
        if u.rol not in ("rrhh", "admin") and datos.tipo not in TIPOS_EMPLEADO:
            raise HTTPException(403, "Esa novedad la carga RRHH o el jefe")
        origen = "empleado"
    else:
        verificar_acceso_empleado(db, u, datos.empleado_id)
        emp = db.get(Empleado, datos.empleado_id)
        origen = "rrhh" if u.rol in ("rrhh", "admin") else "jefe"
    avisos: list[str] = []
    creadas = []
    if datos.tipo in RANGO:
        hasta = datos.fecha_hasta or datos.fecha
        if hasta < datos.fecha:
            raise HTTPException(400, "La fecha hasta es anterior a la fecha desde")
        if datos.tipo == "LIC_VAC":
            avisos = advertencias_vacaciones(db, emp, datos.fecha, hasta)
        for ini, fin in _partir_por_mes(datos.fecha, hasta):
            creadas.append(Novedad(empleado_id=emp.id, tipo=datos.tipo, fecha=ini, fecha_hasta=fin,
                                   cantidad=Decimal((fin - ini).days + 1), detalle=datos.detalle[:300], origen=origen))
    else:
        creadas.append(Novedad(empleado_id=emp.id, tipo=datos.tipo, fecha=datos.fecha, cantidad=datos.cantidad,
                               importe=datos.importe, detalle=datos.detalle[:300], origen=origen))
    for n in creadas:
        if origen == "rrhh":
            n.estado, n.aprobado_por, n.aprobado_ts = "aprobada", u.id, datetime.now(timezone.utc)
        db.add(n)
    db.flush()
    for n in creadas:
        auditar(db, u, "alta_novedad", "novedad", n.id, despues=nov_dict(n), ip=ip_de(request))
    db.commit()
    return {"novedades": [nov_dict(n) for n in creadas], "advertencias": avisos}


@router.get("")
def listar(estado: str | None = None, desde: date | None = None, hasta: date | None = None,
           empleado_id: int | None = None, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    q = select(Novedad)
    if estado:
        q = q.where(Novedad.estado == estado)
    if desde:
        q = q.where(Novedad.fecha >= desde)
    if hasta:
        q = q.where(Novedad.fecha <= hasta)
    if empleado_id:
        q = q.where(Novedad.empleado_id == empleado_id)
    return [nov_dict(n) for n in db.scalars(q.order_by(Novedad.fecha.desc()).limit(3000))
            if visibles is None or n.empleado_id in visibles]


class DecisionIn(BaseModel):
    aprobar: bool
    motivo: str = ""


@router.post("/{nid}/decidir")
def decidir(nid: int, datos: DecisionIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
            db: Session = Depends(get_db)):
    n = db.get(Novedad, nid)
    if not n:
        raise HTTPException(404, "Novedad inexistente")
    verificar_acceso_empleado(db, u, n.empleado_id)
    if n.empleado_id == u.empleado_id:
        raise HTTPException(409, "No puede aprobar sus propias novedades")
    if n.liquidacion_id:
        raise HTTPException(409, "La novedad ya fue liquidada")
    if not datos.aprobar and len(datos.motivo.strip()) < 3:
        raise HTTPException(400, "Indique el motivo del rechazo")
    antes = {"estado": n.estado}
    n.estado = "aprobada" if datos.aprobar else "rechazada"
    n.motivo_rechazo = "" if datos.aprobar else datos.motivo[:200]
    n.aprobado_por, n.aprobado_ts = u.id, datetime.now(timezone.utc)
    auditar(db, u, "decision_novedad", "novedad", n.id, antes, {"estado": n.estado, "motivo": datos.motivo}, ip_de(request))
    db.commit()
    return nov_dict(n)


# ---------------------------------------------------------------- vacaciones

@router.get("/vacaciones/saldo")
def saldo(anio: int | None = None, empleado_id: int | None = None, u: Usuario = Depends(usuario_actual),
          db: Session = Depends(get_db)):
    emp = empleado_de(u) if empleado_id is None else db.get(Empleado, empleado_id)
    if not emp:
        raise HTTPException(404, "Legajo inexistente")
    verificar_acceso_empleado(db, u, emp.id)
    return saldo_vacaciones(db, emp, anio or date.today().year)


@router.get("/vacaciones/gantt")
def gantt(desde: date, hasta: date, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return gantt_vacaciones(db, desde, hasta, ids_a_cargo(db, u))


@router.get("/vacaciones/control")
def control_vacaciones(anio: int, u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")), db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    filas = []
    for e in db.scalars(select(Empleado).where(Empleado.activo).order_by(Empleado.apellido)):
        if visibles is not None and e.id not in visibles:
            continue
        s = saldo_vacaciones(db, e, anio)
        filas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "legajo": e.legajo, "sucursal": e.sucursal.nombre,
                      **s})
    return filas


# ---------------------------------------------------------------- certificados médicos

@router.post("/certificados")
async def subir_certificado(request: Request, archivo: UploadFile = File(...), novedad_id: int | None = Form(None),
                            u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    emp = empleado_de(u)
    if novedad_id:
        n = db.get(Novedad, novedad_id)
        if not n or n.empleado_id != emp.id:
            raise HTTPException(404, "Licencia inexistente")
    contenido = await archivo.read()
    if len(contenido) > 10_000_000:
        raise HTTPException(413, "El archivo supera 10 MB")
    if (archivo.content_type or "") not in MIME_OK:
        raise HTTPException(415, "Formato no admitido (PDF o foto)")
    carpeta = settings.storage_dir / "certificados" / str(emp.id)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{secrets.token_hex(12)}.bin"
    ruta.write_bytes(cifrar(contenido))
    c = Certificado(empleado_id=emp.id, novedad_id=novedad_id, nombre_archivo=(archivo.filename or "certificado")[:200],
                    mime=archivo.content_type, ruta=str(ruta), sha256=hashlib.sha256(contenido).hexdigest())
    db.add(c)
    db.flush()
    auditar(db, u, "subida_certificado", "certificado", c.id, ip=ip_de(request))
    db.commit()
    return {"id": c.id, "estado": c.estado}


def _cert_dict(c: Certificado, db: Session) -> dict:
    e = db.get(Empleado, c.empleado_id)
    return {"id": c.id, "empleado_id": c.empleado_id, "empleado": e.nombre_completo, "novedad_id": c.novedad_id,
            "nombre_archivo": c.nombre_archivo, "estado": c.estado, "subido": c.subido.isoformat()}


@router.get("/certificados")
def certificados(estado: str | None = None, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    q = select(Certificado)
    if u.rol not in ("rrhh", "admin"):  # datos de salud: sólo RRHH ve los de todos
        q = q.where(Certificado.empleado_id == (u.empleado_id or -1))
    if estado:
        q = q.where(Certificado.estado == estado)
    return [_cert_dict(c, db) for c in db.scalars(q.order_by(Certificado.subido.desc()))]


@router.get("/certificados/{cid}/archivo")
def descargar_certificado(cid: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    c = db.get(Certificado, cid)
    if not c or (u.rol not in ("rrhh", "admin") and c.empleado_id != u.empleado_id):
        raise HTTPException(404, "Certificado inexistente")
    auditar(db, u, "lectura_certificado", "certificado", c.id, ip=ip_de(request))
    db.commit()
    from pathlib import Path
    return Response(descifrar(Path(c.ruta).read_bytes()), media_type=c.mime,
                    headers={"Content-Disposition": f'inline; filename="{c.nombre_archivo}"'})


@router.post("/certificados/{cid}/validar")
def validar_certificado(cid: int, datos: DecisionIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                        db: Session = Depends(get_db)):
    c = db.get(Certificado, cid)
    if not c:
        raise HTTPException(404, "Certificado inexistente")
    c.estado, c.validado_por = ("validado" if datos.aprobar else "rechazado"), u.id
    if c.novedad_id:
        n = db.get(Novedad, c.novedad_id)
        if n and not n.liquidacion_id:
            n.estado = "aprobada" if datos.aprobar else "rechazada"
            n.motivo_rechazo = "" if datos.aprobar else datos.motivo[:200]
            n.aprobado_por, n.aprobado_ts = u.id, datetime.now(timezone.utc)
            if datos.aprobar:  # la ausencia automática del mismo día deja de ser injustificada
                for a in db.scalars(select(Novedad).where(
                        Novedad.empleado_id == n.empleado_id, Novedad.tipo == "AUS_INJ", Novedad.origen == "sistema",
                        Novedad.fecha >= n.fecha, Novedad.fecha <= (n.fecha_hasta or n.fecha),
                        Novedad.liquidacion_id.is_(None))):
                    a.estado, a.motivo_rechazo = "rechazada", "Justificada con certificado médico"
    auditar(db, u, "validacion_certificado", "certificado", c.id, despues={"estado": c.estado}, ip=ip_de(request))
    db.commit()
    return _cert_dict(c, db)
