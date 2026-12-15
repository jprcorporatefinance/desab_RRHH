from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..asistencia import TZ, _aware, _licencia, feriado_de
from ..db import get_db
from ..models import (AgenteRed, Certificado, Dispositivo, DocumentoLegajo, Empleado, Fichada, JornadaDia, Liquidacion,
                      Novedad, PresenciaRed, Recibo, Sucursal, Usuario)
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
    # presupuesto de personal del mes (15/12/2026) y personas con recibo en la mensual
    from ..presupuesto import CLAVE as PP_CLAVE, del_mes
    ppto = del_mes(get_param(db, PP_CLAVE) or {}, periodo)
    personas: dict[int, set] = {}
    for liq in liqs:
        if liq.tipo == "MENSUAL":
            for r in liq.recibos:
                if visibles is None or r.empleado_id in visibles:
                    personas.setdefault(r.snapshot.get("sucursal_id"), set()).add(r.empleado_id)
    if visibles is None:   # una sucursal presupuestada sin horas ni recibos en el mes también se muestra (costo 0 contra su presupuesto)
        for sid in ppto:
            if sid not in filas:
                s = db.get(Sucursal, sid)
                filas[sid] = {"sucursal_id": sid, "sucursal": s.nombre if s else f"Sucursal {sid}", "horas": 0.0,
                              "horas_teoricas": 0.0, "horas_extra": 0.0, "dias_ausente": 0, "dias_esperados": 0,
                              "tardanzas": 0, "costo_laboral": "0", "margen_bruto": None, "costo_sobre_margen_pct": None}
    for sid, f in filas.items():
        p = ppto.get(sid) if sid is not None else None
        f["costo_ppto"] = p.get("costo") if p else None
        f["personas_ppto"] = p.get("personas") if p else None
        f["personas"] = len(personas.get(sid, ())) if liqs else None
        f["costo_desvio_pct"] = (round(100 * (float(f["costo_laboral"]) - p["costo"]) / p["costo"], 1)
                                 if p and p.get("costo") and liqs else None)
        f["ausentismo_pct"] = round(100 * f["dias_ausente"] / f["dias_esperados"], 1) if f["dias_esperados"] else 0
        for k in ("horas", "horas_teoricas", "horas_extra"):
            f[k] = round(f[k], 1)
        mb = margen.get(str(sid))
        if mb:
            f["margen_bruto"] = str(mb)
            f["costo_sobre_margen_pct"] = round(100 * float(Decimal(f["costo_laboral"]) / Decimal(str(mb))), 1)
    return {"periodo": periodo, "objetivo_costo_sobre_margen_pct": 11, "sucursales": sorted(filas.values(),
                                                                                          key=lambda x: x["sucursal"] or "")}




# ---------------------------------------------------------------- recorrido del mes de sueldos (15/12/2026)
# El flujograma que guía a RRHH (y que mira la Dirección): las etapas del procedimiento «mensual» en orden, cada una con
# su estado real (novedades, liquidación, firmas, recibos, banco, propuestas para Clarion) y los pasos de la lista de
# control que le tocan. Sólo lee: los pasos se marcan con POST /api/procedimientos/mensual/{liquidacion}/{paso}.
ETAPAS = [
    ("novedades", "Asistencia y novedades", "RRHH y jefes", [0], "/aprobaciones",
     "Que cada novedad del mes (las del proceso nocturno, las de los empleados y las de los jefes) esté aprobada o rechazada, y las fichadas dudosas revisadas."),
    ("calculo", "Cálculo de la liquidación", "RRHH", [1], None,
     "La liquidación del mes calculada con la escala vigente, y cada advertencia del motor revisada."),
    ("gerencias", "Aprobación de gerencias", "Gerencias", [2], None,
     "Cada gerente aprueba (u observa) los recibos de sus sucursales."),
    ("rrhh", "Control de RRHH", "RRHH / Administración", [3], None,
     "Control de RRHH y Administración sobre el total. Quien controla acá no puede firmar por la Dirección."),
    ("direccion", "Firma de la Dirección", "Dirección", [4], None,
     "La Dirección firma con segundo factor y se emiten los recibos PDF firmados. Cada empleado los firma desde su celular."),
    ("banco", "Banco y conciliación", "Tesorería y RRHH", [5, 6], None,
     "El archivo del banco, la transferencia autorizada y la conciliación persona por persona contra el extracto o Clarion."),
    ("arca", "ARCA: LSD, F.931 y pagos", "RRHH y Tesorería", [7, 8, 9, 10, 11], None,
     "Libro de Sueldos Digital, F.931 presentado con su acuse, VEP de seguridad social y pagos de sindicatos, ART y Ganancias."),
    ("clarion", "Asientos en Clarion", "Contabilidad", [12], "/contabilidad",
     "El asiento de sueldos y el de pago: los aprueba Contabilidad con segundo factor y los registra Sistemas."),
    ("cierre", "Cierre del mes", "RRHH", [13], None,
     "Rúbrica del período en el LSD, archivo de las constancias y la liquidación cerrada con su huella: desde ahí no se modifica."),
]


@router.get("/recorrido")
def recorrido(periodo: str, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion", "contable")),
              db: Session = Depends(get_db)):
    from ..models import AprobacionLiquidacion, ConciliacionPago, PasoControl, PropuestaClarion
    from ..params import get_param
    from ..payroll.service import ORDEN, _rangos_mes
    ini, fin = _rangos_mes(periodo)
    liq = db.scalars(select(Liquidacion).where(Liquidacion.periodo == periodo, Liquidacion.tipo == "MENSUAL")
                     .order_by(Liquidacion.numero.desc())).first()
    nivel = ORDEN.get(liq.estado, 0) if liq else -1
    proc = (get_param(db, "procedimientos") or {}).get("mensual") or {"pasos": []}
    hechos = {p.paso: p for p in db.scalars(select(PasoControl).where(PasoControl.procedimiento == "mensual",
                                                                      PasoControl.ref_id == liq.id))} if liq else {}
    pasos = lambda idx: [{"indice": i, "paso": proc["pasos"][i]["paso"], "responsable": proc["pasos"][i].get("responsable", ""),
                          "hecho": bool(hechos.get(i) and hechos[i].hecho)} for i in idx if i < len(proc["pasos"])]
    nov_pend = db.scalar(select(func.count(Novedad.id)).where(Novedad.estado == "pendiente", Novedad.fecha >= ini, Novedad.fecha < fin)) or 0
    fich_rev = db.scalar(select(func.count(Fichada.id)).where(
        Fichada.estado == "revisar", Fichada.ts >= datetime.combine(ini, datetime.min.time(), TZ),
        Fichada.ts < datetime.combine(fin, datetime.min.time(), TZ))) or 0
    recibos = list(db.scalars(select(Recibo).where(Recibo.liquidacion_id == liq.id))) if liq else []
    emitidos = [r for r in recibos if r.pdf_ruta]
    firmados = sum(1 for r in emitidos if r.conformidad == "FIRMADO")
    disconf = sum(1 for r in emitidos if r.conformidad == "DISCONFORME")
    sucs = {db.get(Empleado, r.empleado_id).sucursal_id for r in recibos}
    aprob = list(db.scalars(select(AprobacionLiquidacion).where(AprobacionLiquidacion.liquidacion_id == liq.id))) if liq else []
    suc_ok = {a.sucursal_id for a in aprob if a.nivel == "GERENCIA" and a.decision == "aprobada"}
    observadas = [a for a in aprob if a.decision == "observada"]
    concil = db.scalars(select(ConciliacionPago).where(ConciliacionPago.liquidacion_id == liq.id)
                        .order_by(ConciliacionPago.ts.desc())).first() if liq else None
    props = list(db.scalars(select(PropuestaClarion).where(PropuestaClarion.liquidacion_id == liq.id))) if liq else []
    fmt = lambda ts: _aware(ts).astimezone(TZ).strftime("%d/%m") if ts else ""
    E: dict[str, tuple[str, str]] = {}
    E["novedades"] = (("av", f"{nov_pend} novedades y {fich_rev} fichadas por revisar") if nov_pend or fich_rev else
                      ("ok", "Todo aprobado o revisado"))
    if not liq:
        E["calculo"] = ("pend", "Todavía no se creó la liquidación")
    elif nivel < ORDEN["CALCULADA"]:
        E["calculo"] = ("av", "Creada, falta calcular")
    else:
        adv = len(liq.advertencias or [])
        E["calculo"] = ("ok", f"{len(recibos)} recibos" + (f" · {adv} advertencias" if adv else ""))
    if nivel >= ORDEN["APROBADA_GERENCIAS"]:
        E["gerencias"] = ("ok", f"{len(sucs)} sucursales aprobadas")
    elif nivel == ORDEN["CALCULADA"]:
        E["gerencias"] = ("no" if observadas else "av", f"{len(suc_ok & sucs)} de {len(sucs)} sucursales" + (f" · {len(observadas)} observadas" if observadas else ""))
    else:
        E["gerencias"] = ("pend", "Después del cálculo")
    E["rrhh"] = ("ok", "Controlada el " + fmt(liq.aprobada_rrhh_ts)) if nivel >= ORDEN["APROBADA_RRHH"] else \
                ("av", "Lista para controlar") if nivel == ORDEN["APROBADA_GERENCIAS"] else ("pend", "Después de las gerencias")
    if nivel >= ORDEN["FIRMADA_DIRECCION"]:
        E["direccion"] = ("no" if disconf else "ok", f"Firmó el {fmt(liq.firmada_direccion_ts)} · {firmados} de {len(emitidos)} recibos firmados" + (f" · {disconf} en disconformidad" if disconf else ""))
    else:
        E["direccion"] = ("av", "Lista para firmar") if nivel == ORDEN["APROBADA_RRHH"] else ("pend", "Después del control de RRHH")
    if liq and liq.pago_estado == "conciliado":
        E["banco"] = ("ok", "Pago conciliado")
    elif liq and liq.pago_estado == "con_diferencias":
        E["banco"] = ("no", f"Conciliación con {concil.diferencias if concil else 'algunas'} diferencias")
    elif liq and liq.archivo_banco_ts:
        E["banco"] = ("av", "Archivo generado el " + fmt(liq.archivo_banco_ts) + ", falta conciliar")
    else:
        E["banco"] = ("av", "Falta el archivo del banco") if nivel >= ORDEN["FIRMADA_DIRECCION"] else ("pend", "Después de la firma")
    pa = pasos([7, 8, 9, 10, 11]); ka = sum(p["hecho"] for p in pa)
    E["arca"] = ("ok", "Presentado y pagado") if pa and ka == len(pa) else ("av", f"{ka} de {len(pa)} pasos") if ka or nivel >= ORDEN["FIRMADA_DIRECCION"] else ("pend", "Después de la firma")
    if props and all(p.estado == "registrada" for p in props):
        E["clarion"] = ("ok", f"{len(props)} asientos registrados")
    elif any(p.estado in ("rechazada", "error") for p in props):
        E["clarion"] = ("no", "Un asiento rechazado o con error")
    elif props:
        E["clarion"] = ("av", f"{sum(p.estado == 'registrada' for p in props)} de {len(props)} registrados · {sum(p.estado == 'propuesta' for p in props)} por aprobar")
    else:
        E["clarion"] = ("pend", "Sale al firmar la Dirección")
    E["cierre"] = ("ok", "Cerrada · huella " + (liq.hash_cierre or "")[:10]) if liq and liq.estado == "CERRADA" else ("pend", "Al final")
    ir_liq = f"/liquidaciones/{liq.id}" if liq else "/liquidaciones"
    nodos = []
    for i, (eid, n, resp, idx, ir, d) in enumerate(ETAPAS):
        e, t = E[eid]
        nodos.append({"id": eid, "n": n, "orden": i + 1, "responsable": resp, "e": e, "t": t, "d": d,
                      "ir": ir or ir_liq, "pasos": pasos(idx) if liq else []})
    actual = next((x["id"] for x in nodos if x["e"] != "ok"), "cierre")
    return {"periodo": periodo, "actual": actual, "nodos": nodos,
            "liquidacion": {"id": liq.id, "estado": liq.estado, "recibos": len(recibos), "neto": str(sum((r.neto for r in recibos), Decimal("0")))} if liq else None,
            "puede_marcar": u.rol in ("rrhh", "admin", "gerente", "contable", "direccion") and liq is not None}
