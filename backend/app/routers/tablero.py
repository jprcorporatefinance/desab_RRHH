from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..asistencia import TZ, _aware, _licencia, feriado_de
from ..db import get_db
from ..models import (AgenteRed, Certificado, Dispositivo, DocumentoLegajo, Empleado, Fichada, JornadaDia, Liquidacion,
                      Novedad, PresenciaRed, Recibo, Usuario)
from ..security import ids_a_cargo, requiere

router = APIRouter(prefix="/api/tablero", tags=["tablero"])


@router.get("/en-vivo")
def en_vivo(u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")), db: Session = Depends(get_db)):
    """Quién está trabajando ahora, dónde fichó y si está conectado a la red de la sucursal."""
    visibles = ids_a_cargo(db, u)
    hoy = datetime.now(TZ).date()
    ini = datetime.combine(hoy, datetime.min.time(), TZ).astimezone(timezone.utc)
    personas, por_suc = [], {}
    conectados = {p.empleado_id for p in db.scalars(select(PresenciaRed).where(PresenciaRed.abierta,
                  PresenciaRed.hasta >= datetime.now(timezone.utc) - timedelta(minutes=20)))}
    for e in db.scalars(select(Empleado).where(Empleado.activo).order_by(Empleado.apellido)):
        if visibles is not None and e.id not in visibles:
            continue
        fich = list(db.scalars(select(Fichada).where(Fichada.empleado_id == e.id, Fichada.ts >= ini,
                                                     Fichada.estado != "anulada").order_by(Fichada.ts)))
        ultima = fich[-1] if fich else None
        laborable = str(hoy.isoweekday()) in e.dias_laborables.split(",")
        if ultima and ultima.tipo == "E":
            estado = "trabajando"
        elif ultima:
            estado = "se_retiro"
        elif _licencia(db, e.id, hoy):
            estado = "licencia"
        elif feriado_de(db, e, hoy):
            estado = "feriado"
        elif not laborable:
            estado = "franco"
        else:
            estado = "sin_fichar"
        s = por_suc.setdefault(e.sucursal_id, {"sucursal_id": e.sucursal_id, "sucursal": e.sucursal.nombre,
                                               "lat": e.sucursal.lat, "lon": e.sucursal.lon, "trabajando": 0,
                                               "se_retiro": 0, "licencia": 0, "sin_fichar": 0, "franco": 0,
                                               "feriado": 0, "a_revisar": 0, "total": 0})
        s[estado] += 1
        s["total"] += 1
        s["a_revisar"] += sum(1 for f in fich if f.estado == "revisar")
        personas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "sucursal_id": e.sucursal_id,
                         "sucursal": e.sucursal.nombre, "puesto": e.puesto.nombre if e.puesto else "", "estado": estado,
                         "entrada": fich[0].ts.astimezone(TZ).strftime("%H:%M") if fich and fich[0].tipo == "E" else None,
                         "ultima_fichada": ultima.ts.astimezone(TZ).strftime("%H:%M") if ultima else None,
                         "lat": ultima.lat if ultima else None, "lon": ultima.lon if ultima else None,
                         "dentro_geocerca": ultima.dentro_geocerca if ultima else None,
                         "a_revisar": any(f.estado == "revisar" for f in fich), "en_red": e.id in conectados,
                         "horario": f"{e.horario_entrada}–{e.horario_salida}"})
    return {"fecha": hoy.isoformat(), "hora": datetime.now(TZ).strftime("%H:%M"),
            "resumen": {k: sum(s[k] for s in por_suc.values()) for k in
                        ("trabajando", "se_retiro", "licencia", "sin_fichar", "franco", "feriado", "a_revisar", "total")},
            "sucursales": sorted(por_suc.values(), key=lambda x: x["sucursal"]), "personas": personas}


@router.get("/alertas")
def alertas(u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")), db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    filtro = (lambda q, col: q if visibles is None else q.where(col.in_(visibles or {-1})))
    hace7 = datetime.now(timezone.utc) - timedelta(days=7)
    out = {
        "fichadas_a_revisar": db.scalar(filtro(select(func.count(Fichada.id)).where(
            Fichada.estado == "revisar", Fichada.ts >= hace7), Fichada.empleado_id)),
        "novedades_pendientes": db.scalar(filtro(select(func.count(Novedad.id)).where(Novedad.estado == "pendiente"),
                                                 Novedad.empleado_id)),
    }
    if u.rol in ("rrhh", "admin"):
        hoy = date.today()
        out.update({
            "certificados_pendientes": db.scalar(select(func.count(Certificado.id)).where(Certificado.estado == "pendiente")),
            "celulares_por_aprobar": db.scalar(select(func.count(Dispositivo.id)).where(Dispositivo.aprobado.is_(False))),
            "agentes_red_sin_contacto": [a.nombre for a in db.scalars(select(AgenteRed).where(AgenteRed.activo))
                                         if not a.ultimo_contacto or
                                         datetime.now(timezone.utc) - _aware(a.ultimo_contacto) > timedelta(minutes=30)],
            "documentos_por_vencer": db.scalar(select(func.count(DocumentoLegajo.id)).where(
                DocumentoLegajo.vence.is_not(None), DocumentoLegajo.vence <= hoy + timedelta(days=30))),
            "recibos_sin_firmar": db.scalar(select(func.count(Recibo.id)).where(
                Recibo.pdf_ruta.is_not(None), Recibo.conformidad.is_(None))),
            "liquidaciones_con_diferencias_de_pago": db.scalar(select(func.count(Liquidacion.id)).where(
                Liquidacion.pago_estado == "con_diferencias")),
        })
    return out


@router.get("/mes")
def mes(periodo: str, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")), db: Session = Depends(get_db)):
    """Horas, ausentismo, extras y costo laboral del mes por sucursal (con margen bruto si está cargado)."""
    from ..params import get_param
    from ..payroll.service import _rangos_mes
    visibles = ids_a_cargo(db, u)
    ini, fin = _rangos_mes(periodo)
    filas: dict[int, dict] = {}
    for j in db.scalars(select(JornadaDia).where(JornadaDia.fecha >= ini, JornadaDia.fecha < fin)):
        if visibles is not None and j.empleado_id not in visibles:
            continue
        e = db.get(Empleado, j.empleado_id)
        f = filas.setdefault(e.sucursal_id, {"sucursal_id": e.sucursal_id, "sucursal": e.sucursal.nombre, "horas": 0.0,
                                             "horas_teoricas": 0.0, "horas_extra": 0.0, "dias_ausente": 0,
                                             "dias_esperados": 0, "tardanzas": 0, "costo_laboral": "0",
                                             "margen_bruto": None, "costo_sobre_margen_pct": None})
        f["horas"] += j.minutos_trabajados / 60
        f["horas_teoricas"] += j.minutos_teoricos / 60
        f["horas_extra"] += j.extra_min / 60
        f["tardanzas"] += 1 if j.tardanza_min else 0
        if j.minutos_teoricos:
            f["dias_esperados"] += 1
            f["dias_ausente"] += 1 if j.estado == "ausente" else 0
    liqs = list(db.scalars(select(Liquidacion).where(Liquidacion.periodo == periodo)))
    margen = (get_param(db, "margen_bruto") or {}).get(periodo, {})
    for liq in liqs:
        for r in liq.recibos:
            sid = r.snapshot.get("sucursal_id")
            if visibles is not None and r.empleado_id not in visibles:
                continue
            f = filas.setdefault(sid, {"sucursal_id": sid, "sucursal": r.snapshot.get("sucursal"), "horas": 0.0,
                                       "horas_teoricas": 0.0, "horas_extra": 0.0, "dias_ausente": 0, "dias_esperados": 0,
                                       "tardanzas": 0, "costo_laboral": "0", "margen_bruto": None,
                                       "costo_sobre_margen_pct": None})
            f["costo_laboral"] = str(Decimal(f["costo_laboral"]) + Decimal(r.remunerativo) + Decimal(r.no_remunerativo)
                                     + Decimal(r.contribuciones))
    for sid, f in filas.items():
        f["ausentismo_pct"] = round(100 * f["dias_ausente"] / f["dias_esperados"], 1) if f["dias_esperados"] else 0
        for k in ("horas", "horas_teoricas", "horas_extra"):
            f[k] = round(f[k], 1)
        mb = margen.get(str(sid))
        if mb:
            f["margen_bruto"] = str(mb)
            f["costo_sobre_margen_pct"] = round(100 * float(Decimal(f["costo_laboral"]) / Decimal(str(mb))), 1)
    return {"periodo": periodo, "objetivo_costo_sobre_margen_pct": 11, "sucursales": sorted(filas.values(),
                                                                                          key=lambda x: x["sucursal"] or "")}


