"""Propuestas de registración contable en Clarion generadas por la liquidación."""
import hashlib
import json
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Liquidacion, PropuestaClarion
from .params import get_param
from .payroll.exports import asiento_lineas


def _guardar(db: Session, liq: Liquidacion, tipo: str, fecha, descripcion: str, lineas: list[dict],
             avisos: list[str]) -> PropuestaClarion:
    serial = [{**l, "debe": f"{Decimal(l['debe']):.2f}", "haber": f"{Decimal(l['haber']):.2f}"} for l in lineas]
    sha = hashlib.sha256(json.dumps([liq.id, tipo, serial], sort_keys=True).encode()).hexdigest()
    previa = db.scalars(select(PropuestaClarion).where(PropuestaClarion.liquidacion_id == liq.id,
                                                       PropuestaClarion.tipo == tipo,
                                                       PropuestaClarion.estado.in_(["propuesta", "aprobada", "registrada"]))).first()
    if previa and previa.sha256 == sha:
        return previa
    if previa and previa.estado == "propuesta":
        previa.estado, previa.observacion = "rechazada", "Reemplazada por una propuesta nueva"
    p = PropuestaClarion(liquidacion_id=liq.id, tipo=tipo, fecha=fecha, descripcion=descripcion[:200], lineas=serial,
                         avisos=avisos, total_debe=sum((Decimal(l["debe"]) for l in serial), Decimal(0)),
                         total_haber=sum((Decimal(l["haber"]) for l in serial), Decimal(0)), sha256=sha)
    db.add(p)
    db.flush()
    return p


def proponer_devengamiento(db: Session, liq: Liquidacion) -> PropuestaClarion:
    lineas, avisos = asiento_lineas(liq, get_param(db, "cuentas_contables"))
    return _guardar(db, liq, "ASIENTO_DEVENGAMIENTO", liq.fecha_pago,
                    f"Sueldos y cargas sociales {liq.periodo} ({liq.tipo} N° {liq.numero})", lineas, avisos)


def proponer_pago(db: Session, liq: Liquidacion, total_pagado: Decimal) -> PropuestaClarion:
    cuentas = get_param(db, "cuentas_contables")
    lineas = [{"cuenta": cuentas.get("remuneraciones_a_pagar", "A_COMPLETAR"), "debe": total_pagado,
               "haber": Decimal(0), "detalle": f"Pago de haberes {liq.periodo}"},
              {"cuenta": cuentas.get("banco_sueldos", "A_COMPLETAR"), "debe": Decimal(0), "haber": total_pagado,
               "detalle": f"Transferencias de haberes {liq.periodo} (conciliadas)"}]
    avisos = [f"Cuenta sin definir para: {l['detalle']}" for l in lineas if "A_COMPLETAR" in l["cuenta"]]
    return _guardar(db, liq, "ASIENTO_PAGO", liq.fecha_pago, f"Pago de haberes {liq.periodo}", lineas, avisos)
