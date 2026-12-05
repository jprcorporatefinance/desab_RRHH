from datetime import datetime, timezone

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..integraciones import clarion
from ..integraciones.arca import ArcaCliente
from ..models import Parametro, PropuestaClarion, Recibo, Sucursal, Usuario
from ..params import get_param
from ..security import auditar, clave_publica_pem, ip_de, requiere, verificar_firma, verificar_totp

router = APIRouter(tags=["integraciones"])


@router.get("/api/integraciones/estado")
def estado(u: Usuario = Depends(requiere("rrhh", "direccion"))):
    return {"clarion": clarion.estado(), "arca": ArcaCliente().estado()}


@router.post("/api/integraciones/clarion/sucursales")
def importar_sucursales(request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    """Trae las sucursales de Clarion (mismo IdSucursal). Respeta la geocerca ya cargada."""
    try:
        filas = clarion.sucursales(get_param(db, "clarion_consultas"))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    nuevas = 0
    for f in filas:
        s = db.get(Sucursal, f["id"])
        if s is None:
            db.add(Sucursal(id=f["id"], nombre=f["nombre"], qr_secret=pyotp.random_base32()))
            nuevas += 1
        elif f["nombre"]:
            s.nombre = f["nombre"]
    auditar(db, u, "importar_sucursales_clarion", "sucursal", "", despues={"total": len(filas), "nuevas": nuevas},
            ip=ip_de(request))
    db.commit()
    return {"total": len(filas), "nuevas": nuevas}


@router.post("/api/integraciones/clarion/margen")
def importar_margen(periodo: str, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    """Trae el margen bruto por sucursal del mes para el tablero costo laboral / margen."""
    try:
        margen = clarion.margen_bruto(get_param(db, "clarion_consultas"), periodo)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    valor = dict(get_param(db, "margen_bruto") or {})
    valor[periodo] = margen
    p = db.get(Parametro, "margen_bruto")
    p.valor, p.actualizado = valor, datetime.now(timezone.utc)
    auditar(db, u, "importar_margen_clarion", "parametro", "margen_bruto", despues={"periodo": periodo,
                                                                                    "sucursales": len(margen)},
            ip=ip_de(request))
    db.commit()
    return {"periodo": periodo, "sucursales": len(margen), "aviso": clarion.AVISO_MARGEN}


# ---------------------------------------------------------------- verificación pública de recibos

@router.get("/api/publico/verificar/{codigo}")
def verificar_recibo(codigo: str, db: Session = Depends(get_db)):
    """Cualquiera con el QR puede comprobar que el recibo es auténtico (no muestra importes)."""
    from sqlalchemy import select
    r = db.scalars(select(Recibo).where(Recibo.codigo_verificacion == codigo[:32])).first()
    if not r or not r.pdf_sha256:
        return {"valido": False}
    return {"valido": verificar_firma(r.pdf_sha256.encode(), r.firma_empleador or ""),
            "empleador": "DESAB S.A.", "legajo": r.snapshot.get("legajo"), "periodo": r.liquidacion.periodo,
            "tipo": r.liquidacion.tipo, "sha256_pdf": r.pdf_sha256, "aprobado_por": r.firma_directorio_por,
            "conformidad_empleado": r.conformidad,
            "conformidad_fecha": r.conformidad_ts.isoformat() if r.conformidad_ts else None}


@router.get("/api/publico/clave-publica")
def clave_publica():
    return {"algoritmo": "RSA-PSS SHA-256", "pem": clave_publica_pem()}


# ---------------------------------------------------------------- propuestas de registración en Clarion

def _prop_dict(p: PropuestaClarion) -> dict:
    return {"id": p.id, "liquidacion_id": p.liquidacion_id, "tipo": p.tipo, "fecha": p.fecha.isoformat() if p.fecha else None,
            "descripcion": p.descripcion, "lineas": p.lineas, "avisos": p.avisos, "total_debe": str(p.total_debe),
            "total_haber": str(p.total_haber), "balancea": p.total_debe == p.total_haber, "estado": p.estado,
            "observacion": p.observacion, "referencia_clarion": p.referencia_clarion, "sha256": p.sha256,
            "aprobado_ts": p.aprobado_ts.isoformat() if p.aprobado_ts else None,
            "registrado_ts": p.registrado_ts.isoformat() if p.registrado_ts else None}


@router.get("/api/clarion/propuestas")
def propuestas(estado: str | None = None, u: Usuario = Depends(requiere("contable", "rrhh", "direccion")),
               db: Session = Depends(get_db)):
    from sqlalchemy import select
    q = select(PropuestaClarion).order_by(PropuestaClarion.creado.desc())
    if estado:
        q = q.where(PropuestaClarion.estado == estado)
    return [_prop_dict(p) for p in db.scalars(q.limit(300))]


class DecisionContableIn(BaseModel):
    aprobar: bool
    observacion: str = ""
    totp: str | None = None


@router.post("/api/clarion/propuestas/{pid}/decidir")
def decidir_propuesta(pid: int, datos: DecisionContableIn, request: Request, u: Usuario = Depends(requiere("contable")),
                      db: Session = Depends(get_db)):
    """Aprobación del operativo contable (Antonela): sólo lo aprobado pasa a registración."""
    p = db.get(PropuestaClarion, pid)
    if not p or p.estado != "propuesta":
        raise HTTPException(409, "La propuesta no está pendiente")
    if u.totp_activo and not verificar_totp(u, datos.totp):
        raise HTTPException(401, "Confirme con el código de su app de autenticación")
    if datos.aprobar and (p.total_debe != p.total_haber or any("A_COMPLETAR" in l["cuenta"] or "SIN_CUENTA" in l["cuenta"]
                                                             for l in p.lineas)):
        raise HTTPException(409, "No se puede aprobar: el asiento no balancea o tiene cuentas sin definir")
    if not datos.aprobar and len(datos.observacion.strip()) < 5:
        raise HTTPException(400, "Indique la observación")
    p.estado = "aprobada" if datos.aprobar else "rechazada"
    p.aprobado_por, p.aprobado_ts, p.observacion = u.id, datetime.now(timezone.utc), datos.observacion[:500]
    auditar(db, u, "decision_contable", "propuesta_clarion", pid, despues={"estado": p.estado, "sha256": p.sha256},
            ip=ip_de(request))
    db.commit()
    return _prop_dict(p)


@router.get("/api/clarion/propuestas/{pid}/archivo")
def archivo_propuesta(pid: int, request: Request, u: Usuario = Depends(requiere("contable", "admin")),
                      db: Session = Depends(get_db)):
    from ..integraciones.clarion_registro import archivo_importacion
    p = db.get(PropuestaClarion, pid)
    if not p or p.estado not in ("aprobada", "registrada"):
        raise HTTPException(409, "Sólo se descarga una propuesta aprobada")
    auditar(db, u, "descarga_importacion_clarion", "propuesta_clarion", pid, ip=ip_de(request))
    db.commit()
    return Response(archivo_importacion(p), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="clarion_{p.tipo.lower()}_{p.id}.csv"'})


class RegistroIn(BaseModel):
    referencia_clarion: str | None = None  # N° de asiento si se importó a mano


@router.post("/api/clarion/propuestas/{pid}/registrar")
def registrar_propuesta(pid: int, datos: RegistroIn, request: Request, u: Usuario = Depends(requiere("admin")),
                        db: Session = Depends(get_db)):
    """Registración en Clarion (Sistemas). Automática si el canal está habilitado; si no, se informa el N° de asiento."""
    from ..integraciones import clarion_registro
    p = db.get(PropuestaClarion, pid)
    if not p or p.estado != "aprobada":
        raise HTTPException(409, "Sólo se registra una propuesta aprobada por Contabilidad")
    if datos.referencia_clarion:
        p.referencia_clarion = datos.referencia_clarion[:60]
    else:
        try:
            p.referencia_clarion = clarion_registro.registrar(p)
        except clarion_registro.RegistroNoHabilitado as e:
            raise HTTPException(409, str(e))
    p.estado, p.registrado_por, p.registrado_ts = "registrada", u.id, datetime.now(timezone.utc)
    auditar(db, u, "registro_clarion", "propuesta_clarion", pid, despues={"referencia": p.referencia_clarion},
            ip=ip_de(request))
    db.commit()
    return _prop_dict(p)
