from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..desempeno import controles_cruzados, indice_valor, resumen_objetivos
from ..models import AvanceObjetivo, Hito, Objetivo, Usuario
from ..security import (auditar, empleado_de, ids_a_cargo, ip_de, requiere, usuario_actual, verificar_acceso_empleado)

router = APIRouter(prefix="/api/desempeno", tags=["desempeño"])


class ObjetivoIn(BaseModel):
    empleado_ids: list[int]
    titulo: str
    descripcion: str = ""
    tipo: str = "RECURRENTE"
    indicador: str = ""
    meta: Decimal = Decimal(1)
    unidad: str = ""
    mayor_es_mejor: bool = True
    peso: Decimal = Decimal(1)
    fuente: str = "manual"
    desde: date
    hasta: date | None = None


@router.post("/objetivos")
def crear_objetivos(datos: ObjetivoIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
                    db: Session = Depends(get_db)):
    """La gerencia o el jefe define objetivos (a una persona o a todo un equipo de una vez)."""
    if datos.tipo not in ("RECURRENTE", "PUNTUAL") or datos.fuente not in ("manual", "asistencia", "clarion"):
        raise HTTPException(400, "Tipo o fuente inválidos")
    ids = []
    for eid in datos.empleado_ids:
        verificar_acceso_empleado(db, u, eid)
        if eid == u.empleado_id:
            raise HTTPException(409, "Sus propios objetivos los define su superior")
        o = Objetivo(empleado_id=eid, creado_por=u.id, **datos.model_dump(exclude={"empleado_ids"}))
        db.add(o)
        db.flush()
        ids.append(o.id)
    auditar(db, u, "alta_objetivos", "objetivo", ",".join(map(str, ids)), despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"ids": ids}


@router.post("/objetivos/{oid}/baja")
def baja_objetivo(oid: int, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")), db: Session = Depends(get_db)):
    o = db.get(Objetivo, oid)
    if not o:
        raise HTTPException(404, "Objetivo inexistente")
    verificar_acceso_empleado(db, u, o.empleado_id)
    o.activo = False
    auditar(db, u, "baja_objetivo", "objetivo", oid, ip=ip_de(request))
    db.commit()
    return {"ok": True}


@router.get("/objetivos")
def objetivos(periodo: str, empleado_id: int | None = None, u: Usuario = Depends(usuario_actual),
              db: Session = Depends(get_db)):
    eid = empleado_id or empleado_de(u).id
    verificar_acceso_empleado(db, u, eid)
    return resumen_objetivos(db, eid, periodo)


@router.get("/equipo")
def equipo(periodo: str, u: Usuario = Depends(requiere("jefe", "rrhh")), db: Session = Depends(get_db)):
    """Cumplimiento de objetivos del equipo a cargo (jefes y gerentes)."""
    from ..models import Empleado
    visibles = ids_a_cargo(db, u)
    filas = []
    for e in db.scalars(select(Empleado).where(Empleado.activo).order_by(Empleado.apellido)):
        if (visibles is not None and e.id not in visibles) or e.id == u.empleado_id:
            continue
        r = resumen_objetivos(db, e.id, periodo)
        filas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "sucursal": e.sucursal.nombre,
                      "objetivos": len(r["objetivos"]), "cumplimiento_pct": r["cumplimiento_ponderado_pct"],
                      "sin_informar": sum(1 for o in r["objetivos"] if o["valor"] is None)})
    return filas


class AvanceIn(BaseModel):
    periodo: str
    valor: Decimal
    comentario: str = ""


@router.post("/objetivos/{oid}/avance")
def informar_avance(oid: int, datos: AvanceIn, request: Request, u: Usuario = Depends(usuario_actual),
                    db: Session = Depends(get_db)):
    """El empleado informa su avance; el jefe lo valida (si lo informa el jefe, queda validado)."""
    o = db.get(Objetivo, oid)
    if not o:
        raise HTTPException(404, "Objetivo inexistente")
    verificar_acceso_empleado(db, u, o.empleado_id)
    av = db.scalars(select(AvanceObjetivo).where(AvanceObjetivo.objetivo_id == oid,
                                                 AvanceObjetivo.periodo == datos.periodo)).first()
    if av and av.validado_por and u.empleado_id == o.empleado_id:
        raise HTTPException(409, "El avance ya fue validado por su jefe")
    if av is None:
        av = AvanceObjetivo(objetivo_id=oid, periodo=datos.periodo)
        db.add(av)
    av.valor, av.comentario, av.cargado_por = datos.valor, datos.comentario[:500], u.id
    if u.empleado_id != o.empleado_id:
        av.validado_por, av.validado_ts = u.id, datetime.now(timezone.utc)
    auditar(db, u, "avance_objetivo", "objetivo", oid, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"ok": True, "validado": bool(av.validado_por)}


@router.post("/avances/{oid}/{periodo}/validar")
def validar_avance(oid: int, periodo: str, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
                   db: Session = Depends(get_db)):
    av = db.scalars(select(AvanceObjetivo).where(AvanceObjetivo.objetivo_id == oid, AvanceObjetivo.periodo == periodo)).first()
    if not av:
        raise HTTPException(404, "Sin avance informado")
    verificar_acceso_empleado(db, u, av.objetivo.empleado_id)
    if av.objetivo.empleado_id == u.empleado_id:
        raise HTTPException(409, "No puede validar sus propios objetivos")
    av.validado_por, av.validado_ts = u.id, datetime.now(timezone.utc)
    auditar(db, u, "validar_avance", "objetivo", oid, despues={"periodo": periodo}, ip=ip_de(request))
    db.commit()
    return {"ok": True}


class HitoIn(BaseModel):
    empleado_id: int
    fecha: date
    titulo: str
    descripcion: str = ""
    impacto: int = 2


@router.post("/hitos")
def registrar_hito(datos: HitoIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")), db: Session = Depends(get_db)):
    verificar_acceso_empleado(db, u, datos.empleado_id)
    if datos.impacto not in (1, 2, 3):
        raise HTTPException(400, "Impacto: 1 bajo, 2 medio, 3 alto")
    h = Hito(registrado_por=u.id, **datos.model_dump())
    db.add(h)
    db.flush()
    auditar(db, u, "hito", "empleado", datos.empleado_id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": h.id}


@router.get("/hitos")
def hitos(empleado_id: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    verificar_acceso_empleado(db, u, empleado_id)
    return [{"id": h.id, "fecha": h.fecha.isoformat(), "titulo": h.titulo, "descripcion": h.descripcion,
             "impacto": h.impacto} for h in db.scalars(select(Hito).where(Hito.empleado_id == empleado_id)
                                                       .order_by(Hito.fecha.desc()))]


@router.get("/controles-cruzados")
def controles(desde: date, hasta: date, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")),
              db: Session = Depends(get_db)):
    if (hasta - desde).days > 62:
        raise HTTPException(400, "Rango máximo: 62 días")
    return controles_cruzados(db, desde, hasta, ids_a_cargo(db, u))


@router.get("/aporte-de-valor")
def aporte_de_valor(periodo: str, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Índice de aporte de valor por persona. EXCLUSIVO de la Dirección (ni RRHH ni gerencias lo ven)."""
    if u.rol not in ("direccion", "admin"):
        raise HTTPException(403, "Información reservada a la Dirección")
    auditar(db, u, "consulta_indice_valor", "desempeno", periodo, ip=ip_de(request))
    db.commit()
    return indice_valor(db, periodo)


@router.get("/informe-mensual")
def informe(periodo: str, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Informe de cada persona contra sus objetivos del mes. Sólo Dirección."""
    from ..informes import informe_mensual
    if u.rol not in ("direccion", "admin"):
        raise HTTPException(403, "Información reservada a la Dirección")
    auditar(db, u, "consulta_informe_mensual", "desempeno", periodo, ip=ip_de(request))
    db.commit()
    return informe_mensual(db, periodo)


@router.post("/informe-mensual/enviar")
def enviar_informe_mensual(periodo: str, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    from ..informes import enviar_informe
    if u.rol not in ("direccion", "admin"):
        raise HTTPException(403, "Información reservada a la Dirección")
    try:
        para = enviar_informe(db, periodo)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    auditar(db, u, "envio_informe_mensual", "desempeno", periodo, despues={"para": para}, ip=ip_de(request))
    db.commit()
    return {"enviado_a": para}


@router.get("/vendedor/{empleado_id}")
def vendedor(empleado_id: int, periodo: str, u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")),
             db: Session = Depends(get_db)):
    """Rentabilidad y cartera del vendedor (Clarion): ventas, margen, clientes nuevos, retenidos y perdidos."""
    from ..integraciones import clarion
    from ..models import Empleado
    verificar_acceso_empleado(db, u, empleado_id)
    e = db.get(Empleado, empleado_id)
    if not e or not e.clarion_vendedor_id:
        raise HTTPException(404, "La persona no tiene IdVendedor de Clarion asignado")
    if not clarion.configurado():
        raise HTTPException(409, "Clarion no configurado")
    return clarion.metricas_vendedor(e.clarion_vendedor_id, periodo)
