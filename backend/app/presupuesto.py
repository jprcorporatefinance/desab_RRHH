"""Presupuesto de personal (15/12/2026): dotación y costo laboral por sucursal y mes del ejercicio, contra lo liquidado.

El ejercicio de DESAB va de julio a junio y se nombra por el año en que termina (2027 = julio de 2026 a junio de 2027).
El presupuesto se guarda en el parámetro «presupuesto_personal» ({"2027": {...}}), así queda en la auditoría como el resto:

    {"estado": "borrador" | "aprobado", "base": "2026-11", "aumentos": {"2027-01": 5.0},
     "celdas": {"2026-07": {"3": {"personas": 4, "costo": 1234567.0}}},
     "propuesto_por": ..., "propuesto_ts": ..., "aprobado_por": ..., "aprobado_ts": ...}

La propuesta sale de datos reales, no de una planilla: la dotación activa de cada sucursal (legajos) por el costo por persona de
la última liquidación mensual (remunerativo + no remunerativo + contribuciones), con los aumentos de paritaria que RRHH indique
mes a mes (acumulativos desde julio) y el aguinaldo en junio y diciembre (medio mes más). RRHH ajusta celda por celda y la
Dirección lo aprueba; aprobado, no se modifica salvo que la Dirección lo reabra.

Lo real es lo liquidado: el costo de todas las liquidaciones del mes (mensual y SAC) y las personas con recibo en la mensual,
por la sucursal del recibo. Se compara en los mismos meses: el presupuesto de los meses que ya tienen liquidación.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Empleado, Liquidacion, Sucursal

CLAVE = "presupuesto_personal"
MESES_SAC = ("06", "12")


def ejercicio_de(periodo: str) -> int:
    a, m = int(periodo[:4]), int(periodo[5:7])
    return a + 1 if m >= 7 else a


def meses_ejercicio(ej: int) -> list[str]:
    return [f"{ej - 1}-{m:02d}" for m in range(7, 13)] + [f"{ej}-{m:02d}" for m in range(1, 7)]


def _f(v) -> float:
    return float(v or 0)


def real(db: Session, meses: list[str]) -> dict[str, dict[int, dict]]:
    """{periodo: {sucursal_id: {"costo", "personas", "estado"}}} desde las liquidaciones de esos meses."""
    out: dict[str, dict[int, dict]] = {}
    for liq in db.scalars(select(Liquidacion).where(Liquidacion.periodo.in_(meses))):
        if not liq.recibos:
            continue
        por = out.setdefault(liq.periodo, {})
        for r in liq.recibos:
            sid = r.snapshot.get("sucursal_id")
            if sid is None:
                continue
            f = por.setdefault(int(sid), {"costo": 0.0, "personas": set(), "estado": liq.estado})
            f["costo"] += _f(r.remunerativo) + _f(r.no_remunerativo) + _f(r.contribuciones)
            if liq.tipo == "MENSUAL":
                f["personas"].add(r.empleado_id)
    for por in out.values():
        for f in por.values():
            f["personas"] = len(f["personas"])
            f["costo"] = round(f["costo"], 2)
    return out


def _indice(meses: list[str], aumentos: dict) -> dict[str, float]:
    """Índice acumulado de salarios por mes (1 en julio sin aumentos): cada aumento rige desde su mes."""
    idx, acc = {}, 1.0
    for m in meses:
        acc *= 1 + _f(aumentos.get(m)) / 100
        idx[m] = acc
    return idx


def proponer(db: Session, ej: int, aumentos: dict, base: str | None = None) -> dict:
    """Propuesta desde lo real: dotación activa × costo por persona de la liquidación mensual de base, con aumentos y SAC."""
    meses = meses_ejercicio(ej)
    q = select(Liquidacion).where(Liquidacion.tipo == "MENSUAL").order_by(Liquidacion.periodo.desc())
    liqs = [l for l in db.scalars(q) if l.recibos and (base is None or l.periodo == base)]
    if not liqs:
        raise ValueError("No hay una liquidación mensual calculada para tomar de base. Calculá la del último mes y volvé a proponer.")
    base_liq = liqs[0]
    costo, pers = defaultdict(float), defaultdict(set)
    for r in base_liq.recibos:
        sid = r.snapshot.get("sucursal_id")
        if sid is None:
            continue
        costo[int(sid)] += _f(r.remunerativo) + _f(r.no_remunerativo) + _f(r.contribuciones)
        pers[int(sid)].add(r.empleado_id)
    tot_c, tot_p = sum(costo.values()), sum(len(v) for v in pers.values())
    prom = tot_c / tot_p if tot_p else 0.0
    activos = defaultdict(int)
    for e in db.scalars(select(Empleado).where(Empleado.activo)):
        activos[e.sucursal_id] += 1
    idx = _indice(meses, aumentos)
    # el costo por persona de la base está a salarios de ese mes: se lleva a salarios de julio para aplicar los aumentos
    i_base = idx.get(base_liq.periodo, 1.0) if base_liq.periodo in idx else 1.0
    celdas: dict[str, dict[str, dict]] = {m: {} for m in meses}
    for sid in sorted(set(activos) | set(costo)):
        n = activos.get(sid, 0)
        if not n:
            continue
        cpp = (costo[sid] / len(pers[sid])) if pers.get(sid) else prom
        for m in meses:
            c = n * cpp / i_base * idx[m]
            if m[5:7] in MESES_SAC:
                c *= 1.5
            celdas[m][str(sid)] = {"personas": n, "costo": round(c, 2)}
    return {"estado": "borrador", "base": base_liq.periodo, "aumentos": {k: _f(v) for k, v in aumentos.items() if _f(v)},
            "celdas": celdas, "costo_por_persona_base": round(prom, 2)}


def vista(db: Session, ej: int, guardado: dict | None, sucursales_visibles: set[int] | None = None) -> dict:
    """Presupuesto contra lo real por sucursal y mes, con el acumulado comparable (meses con liquidación)."""
    meses = meses_ejercicio(ej)
    P = guardado or {}
    C = P.get("celdas") or {}
    R = real(db, meses)
    con_real = [m for m in meses if m in R]
    nombres = {s.id: s for s in db.scalars(select(Sucursal))}
    sids = {int(s) for m in C.values() for s in m} | {s for m in R.values() for s in m}
    if sucursales_visibles is not None:
        sids &= sucursales_visibles
    filas = []
    for sid in sorted(sids, key=lambda s: (nombres[s].nombre if s in nombres else str(s))):
        ms, ap, ar, an, np_, nr = {}, 0.0, 0.0, 0.0, None, None
        for m in meses:
            p = (C.get(m) or {}).get(str(sid))
            r = (R.get(m) or {}).get(sid)
            ms[m] = {"ppto_costo": p and _f(p.get("costo")), "ppto_personas": p and p.get("personas"),
                     "real_costo": r and r["costo"], "real_personas": r and r["personas"]}
            an += _f(p and p.get("costo"))
            if m in R:
                ap += _f(p and p.get("costo"))
                ar += r["costo"] if r else 0.0
                np_ = p.get("personas") if p else 0
                nr = r["personas"] if r else 0
        s = nombres.get(sid)
        filas.append({"id": sid, "nombre": s.nombre if s else f"Sucursal {sid}", "negocio": s.negocio if s else "",
                      "meses": ms, "ppto": round(ap, 2), "real": round(ar, 2), "desvio": round(ar - ap, 2),
                      "desvio_pct": round(100 * (ar - ap) / ap, 1) if ap else None, "anual": round(an, 2),
                      "personas_ppto": np_, "personas_real": nr, "con_ppto": an > 0})
    tp, tr, ta = sum(f["ppto"] for f in filas), sum(f["real"] for f in filas), sum(f["anual"] for f in filas)
    por_mes = {m: {"ppto": round(sum(_f(f["meses"][m]["ppto_costo"]) for f in filas), 2),
                   "real": round(sum(_f(f["meses"][m]["real_costo"]) for f in filas), 2) if m in R else None,
                   "ppto_personas": sum(f["meses"][m]["ppto_personas"] or 0 for f in filas),
                   "real_personas": sum(f["meses"][m]["real_personas"] or 0 for f in filas) if m in R else None} for m in meses}
    return {"ejercicio": ej, "meses": meses, "meses_con_real": con_real, "estado": P.get("estado") if P else None,
            "base": P.get("base"), "aumentos": P.get("aumentos") or {}, "propuesto_por": P.get("propuesto_por"),
            "propuesto_ts": P.get("propuesto_ts"), "aprobado_por": P.get("aprobado_por"), "aprobado_ts": P.get("aprobado_ts"),
            "sucursales": filas, "por_mes": por_mes,
            "total": {"ppto": round(tp, 2), "real": round(tr, 2), "desvio": round(tr - tp, 2),
                      "desvio_pct": round(100 * (tr - tp) / tp, 1) if tp else None, "anual": round(ta, 2),
                      "personas_ppto": sum(f["personas_ppto"] or 0 for f in filas) if con_real else None,
                      "personas_real": sum(f["personas_real"] or 0 for f in filas) if con_real else None}}


def del_mes(guardado_todo: dict, periodo: str) -> dict[int, dict]:
    """Presupuesto de un mes por sucursal ({sid: {"personas", "costo"}}), para el tablero del mes."""
    P = (guardado_todo or {}).get(str(ejercicio_de(periodo))) or {}
    return {int(s): v for s, v in ((P.get("celdas") or {}).get(periodo) or {}).items()}


def sello(usuario) -> dict:
    return {"por": getattr(usuario, "email", None), "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def decimal_ok(v) -> float:
    d = Decimal(str(v))
    if d < 0:
        raise ValueError("El costo no puede ser negativo.")
    return float(round(d, 2))
