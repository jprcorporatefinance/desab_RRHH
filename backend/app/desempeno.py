"""Desempeño: objetivos, cumplimiento, controles cruzados y el índice de aporte de valor.

Controles cruzados (por persona y día), comparando fuentes independientes entre sí:
  fichada (QR + GPS + celular)  ·  conexión a la red de la sucursal  ·  actividad en Clarion  ·  novedades
  - fichó pero el celular no apareció en la red de la sucursal en toda la jornada;
  - estuvo conectado a la red y no fichó;
  - tuvo actividad en Clarion un día de licencia o de ausencia;
  - estuvo presente en un puesto administrativo sin ninguna actividad en Clarion;
  - pidió horas extra que no se ven ni en la red ni en Clarion.
El índice de aporte de valor combina cumplimiento de objetivos, asistencia, productividad e hitos, y lo
compara con el costo laboral de la persona. Sólo lo ve la Dirección.
"""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (AgenteRed, AvanceObjetivo, Empleado, Hito, JornadaDia, Liquidacion, Novedad, Objetivo, Recibo)
from .params import get_param


def _mes(periodo: str) -> tuple[date, date]:
    anio, mes = map(int, periodo.split("-"))
    ini = date(anio, mes, 1)
    return ini, date(anio + (mes == 12), 1 if mes == 12 else mes + 1, 1)


def objetivos_del_periodo(db: Session, emp_id: int, periodo: str) -> list[Objetivo]:
    ini, fin = _mes(periodo)
    return list(db.scalars(select(Objetivo).where(
        Objetivo.empleado_id == emp_id, Objetivo.activo, Objetivo.desde < fin,
        (Objetivo.hasta.is_(None)) | (Objetivo.hasta >= ini))))


def cumplimiento(obj: Objetivo, valor: Decimal | None) -> float | None:
    if valor is None or not obj.meta:
        return None
    meta, v = float(obj.meta), float(valor)
    ratio = v / meta if obj.mayor_es_mejor else (meta / v if v else 1.5)
    return round(max(0.0, min(ratio, 1.5)) * 100, 1)  # tope 150% para que un desvío no tape el resto


def valor_automatico(db: Session, obj: Objetivo, periodo: str) -> Decimal | None:
    """Objetivos medidos sin carga manual: presentismo, puntualidad u horas (desde las jornadas procesadas)."""
    if obj.fuente == "clarion":
        emp = db.get(Empleado, obj.empleado_id)
        if not emp or not emp.clarion_vendedor_id:
            return None
        from .integraciones import clarion
        try:
            m = clarion.metricas_vendedor(emp.clarion_vendedor_id, periodo) if clarion.configurado() else {}
        except Exception:  # noqa: BLE001
            return None
        v = m.get(obj.indicador.strip().lower())
        return None if v is None else Decimal(str(v))
    if obj.fuente != "asistencia":
        return None
    ini, fin = _mes(periodo)
    js = list(db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == obj.empleado_id,
                                                  JornadaDia.fecha >= ini, JornadaDia.fecha < fin)))
    esperados = [j for j in js if j.minutos_teoricos]
    ind = obj.indicador.lower()
    if "puntual" in ind:
        return Decimal(round(100 * sum(1 for j in esperados if not j.tardanza_min) / len(esperados), 1)) if esperados else None
    if "horas" in ind:
        return Decimal(round(sum(j.minutos_trabajados for j in js) / 60, 1))
    return Decimal(round(100 * sum(1 for j in esperados if j.estado != "ausente") / len(esperados), 1)) if esperados else None


def resumen_objetivos(db: Session, emp_id: int, periodo: str) -> dict:
    filas, suma, pesos = [], 0.0, 0.0
    for o in objetivos_del_periodo(db, emp_id, periodo):
        av = db.scalars(select(AvanceObjetivo).where(AvanceObjetivo.objetivo_id == o.id,
                                                     AvanceObjetivo.periodo == periodo)).first()
        valor = av.valor if av and av.valor is not None else valor_automatico(db, o, periodo)
        c = cumplimiento(o, valor)
        if o.tipo == "PUNTUAL" and o.hasta and o.hasta.strftime("%Y-%m") != periodo and c is None:
            continue  # un objetivo puntual cuenta en el mes de su fecha límite o cuando se informa
        filas.append({"id": o.id, "titulo": o.titulo, "tipo": o.tipo, "indicador": o.indicador, "meta": str(o.meta),
                      "unidad": o.unidad, "peso": str(o.peso), "fuente": o.fuente,
                      "valor": None if valor is None else str(valor), "cumplimiento_pct": c,
                      "validado": bool(av and av.validado_por), "comentario": av.comentario if av else "",
                      "hasta": o.hasta.isoformat() if o.hasta else None})
        if c is not None:
            suma += c * float(o.peso)
            pesos += float(o.peso)
    return {"objetivos": filas, "cumplimiento_ponderado_pct": round(suma / pesos, 1) if pesos else None}


# ---------------------------------------------------------------- actividad en Clarion

def actividad_clarion(usuarios: list[int], desde: date, hasta: date) -> dict[tuple[int, date], int] | None:
    """Cantidad de asientos/comprobantes registrados por cada usuario de Clarion y día (sólo lectura)."""
    from .integraciones import clarion
    if not clarion.configurado() or not usuarios:
        return None
    marcas = ",".join(["%s"] * len(usuarios))
    try:
        filas = clarion.consultar(
            f"SELECT Aud_Usuario, DATE(Aud_Fecha), COUNT(*) FROM asientos WHERE Aud_Usuario IN ({marcas}) "
            f"AND Aud_Fecha >= %s AND Aud_Fecha < %s GROUP BY Aud_Usuario, DATE(Aud_Fecha)",
            (*usuarios, desde, hasta + timedelta(days=1)))
    except Exception:  # noqa: BLE001 - sin Clarion, los controles siguen con las otras fuentes
        return None
    return {(int(us), d): int(n) for us, d, n in filas}


# ---------------------------------------------------------------- controles cruzados

def controles_cruzados(db: Session, desde: date, hasta: date, visibles: set[int] | None) -> list[dict]:
    reglas = get_param(db, "indice_valor")
    puestos_erp = {p.lower() for p in reglas.get("puestos_con_actividad_erp", [])}
    empleados = [e for e in db.scalars(select(Empleado).where(Empleado.activo))
                 if visibles is None or e.id in visibles]
    sucursales_con_agente = {a.sucursal_id for a in db.scalars(select(AgenteRed).where(AgenteRed.activo))}
    actividad = actividad_clarion([e.clarion_usuario_id for e in empleados if e.clarion_usuario_id], desde, hasta) or {}
    hay_clarion = bool(actividad)
    alertas = []
    for e in empleados:
        for j in db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == e.id, JornadaDia.fecha >= desde,
                                                     JornadaDia.fecha <= hasta)):
            act = actividad.get((e.clarion_usuario_id, j.fecha), 0) if e.clarion_usuario_id else None
            base = {"empleado_id": e.id, "nombre": e.nombre_completo, "sucursal": e.sucursal.nombre,
                    "fecha": j.fecha.isoformat()}
            if j.entrada and e.sucursal_id in sucursales_con_agente and j.minutos_red == 0:
                alertas.append({**base, "gravedad": "media", "control": "Fichó pero su celular no estuvo en la red de la sucursal"})
            if not j.entrada and j.minutos_red >= 60:
                alertas.append({**base, "gravedad": "media", "control": f"Estuvo {j.minutos_red} min en la red sin fichar"})
            if j.estado in ("licencia", "ausente") and act:
                alertas.append({**base, "gravedad": "alta", "control": f"Registró {act} operaciones en Clarion un día de {j.estado}"})
            if (hay_clarion and e.clarion_usuario_id and j.estado == "ok" and j.minutos_trabajados >= 240 and not act
                    and e.puesto and e.puesto.area.lower() in puestos_erp):
                alertas.append({**base, "gravedad": "baja", "control": "Presente en puesto administrativo sin actividad en Clarion"})
        extras = db.scalars(select(Novedad).where(Novedad.empleado_id == e.id, Novedad.tipo.in_(["HE50", "HE100"]),
                                                  Novedad.origen == "empleado", Novedad.fecha >= desde,
                                                  Novedad.fecha <= hasta))
        for n in extras:
            j = db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == e.id, JornadaDia.fecha == n.fecha)).first()
            if not j or (j.extra_min < float(n.cantidad) * 60 - 30 and j.minutos_red < j.minutos_teoricos + float(n.cantidad) * 60):
                alertas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "sucursal": e.sucursal.nombre,
                                "fecha": n.fecha.isoformat(), "gravedad": "alta",
                                "control": f"Declaró {n.cantidad} h extra que no se ven en fichadas ni en la red"})
    orden = {"alta": 0, "media": 1, "baja": 2}
    return sorted(alertas, key=lambda a: (orden[a["gravedad"]], a["fecha"]))


# ---------------------------------------------------------------- índice de aporte de valor (sólo Dirección)

def indice_valor(db: Session, periodo: str, visibles: set[int] | None = None) -> list[dict]:
    pesos = get_param(db, "indice_valor")["pesos"]
    ini, fin = _mes(periodo)
    empleados = [e for e in db.scalars(select(Empleado).where(Empleado.activo)) if visibles is None or e.id in visibles]
    actividad = actividad_clarion([e.clarion_usuario_id for e in empleados if e.clarion_usuario_id], ini,
                                  fin - timedelta(days=1)) or {}
    filas = []
    for e in empleados:
        js = list(db.scalars(select(JornadaDia).where(JornadaDia.empleado_id == e.id, JornadaDia.fecha >= ini,
                                                      JornadaDia.fecha < fin)))
        esperados = [j for j in js if j.minutos_teoricos]
        asistencia = (100 * sum(1 for j in esperados if j.estado not in ("ausente",) and not j.tardanza_min)
                      / len(esperados)) if esperados else None
        horas = sum(j.minutos_trabajados for j in js) / 60
        ops = sum(n for (u, _), n in actividad.items() if u == e.clarion_usuario_id) if e.clarion_usuario_id else None
        obj = resumen_objetivos(db, e.id, periodo)["cumplimiento_ponderado_pct"]
        hitos = list(db.scalars(select(Hito).where(Hito.empleado_id == e.id, Hito.fecha >= ini, Hito.fecha < fin)))
        rec = db.execute(select(Recibo).join(Liquidacion).where(Recibo.empleado_id == e.id, Liquidacion.periodo == periodo,
                                                                Liquidacion.tipo == "MENSUAL")).scalars().first()
        costo = (Decimal(rec.remunerativo) + Decimal(rec.no_remunerativo) + Decimal(rec.contribuciones)) if rec else None
        filas.append({"empleado_id": e.id, "nombre": e.nombre_completo, "sucursal": e.sucursal.nombre,
                      "puesto": e.puesto.nombre if e.puesto else "", "objetivos_pct": obj,
                      "asistencia_pct": None if asistencia is None else round(asistencia, 1), "horas": round(horas, 1),
                      "operaciones_erp": ops, "ops_por_hora": round(ops / horas, 2) if ops and horas else None,
                      "hitos": len(hitos), "hitos_impacto": sum(h.impacto for h in hitos),
                      "costo_laboral": None if costo is None else str(costo)})
    # productividad relativa: operaciones por hora contra la mediana del mismo puesto
    por_puesto: dict[str, list[float]] = {}
    for f in filas:
        if f["ops_por_hora"] is not None:
            por_puesto.setdefault(f["puesto"], []).append(f["ops_por_hora"])
    for f in filas:
        lista = sorted(por_puesto.get(f["puesto"], []))
        mediana = lista[len(lista) // 2] if lista else None
        f["productividad_pct"] = round(min(150, 100 * f["ops_por_hora"] / mediana), 1) if mediana and f["ops_por_hora"] else None
        f["hitos_pct"] = min(150, 50 * f["hitos_impacto"]) if f["hitos_impacto"] else 0
        partes = {"objetivos": f["objetivos_pct"], "asistencia": f["asistencia_pct"],
                  "productividad": f["productividad_pct"], "hitos": f["hitos_pct"]}
        usados = {k: v for k, v in partes.items() if v is not None}
        total_peso = sum(float(pesos[k]) for k in usados)
        f["indice"] = round(sum(float(pesos[k]) * v for k, v in usados.items()) / total_peso, 1) if total_peso else None
        f["componentes_medidos"] = sorted(usados)
        f["indice_por_millon_de_costo"] = (round(f["indice"] / (float(f["costo_laboral"]) / 1e6), 2)
                                           if f["indice"] is not None and f["costo_laboral"] and float(f["costo_laboral"]) else None)
    return sorted(filas, key=lambda x: (x["indice"] is None, -(x["indice"] or 0)))


