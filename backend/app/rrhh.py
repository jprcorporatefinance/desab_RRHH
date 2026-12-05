"""Servicios de legajo: vacaciones (saldo, planificación, Gantt) y egreso con indemnización automática."""
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Empleado, Liquidacion, Novedad, Recibo
from .params import get_param
from .payroll.engine import D, r2
from .payroll.lct import DatosEgreso, dias_vacaciones, liquidacion_final

NO_HABITUALES = {"1030", "1040", "1045", "1050", "1055", "1070", "1090", "1100"}  # extras, vacaciones, premios, SAC


def _rem_habitual(rec: Recibo) -> Decimal:
    return sum((D(l["importe"]) for l in rec.lineas if l["tipo"] == "REM" and l["codigo"] not in NO_HABITUALES),
               Decimal(0))


def _recibos_mensuales(db: Session, emp_id: int, desde: str, hasta: str) -> list[tuple[Recibo, Liquidacion]]:
    return list(db.execute(select(Recibo, Liquidacion).join(Liquidacion).where(
        Recibo.empleado_id == emp_id, Liquidacion.tipo == "MENSUAL",
        Liquidacion.estado.in_(["CALCULADA", "APROBADA_RRHH", "FIRMADA_DIRECCION", "CERRADA"]),
        Liquidacion.periodo >= desde, Liquidacion.periodo <= hasta).order_by(Liquidacion.periodo)))


# ---------------------------------------------------------------- vacaciones

def dias_vac_gozados(db: Session, emp_id: int, anio: int) -> Decimal:
    """Días corridos de vacaciones aprobadas imputadas al año (período vacacional oct-abr incluido)."""
    total = Decimal(0)
    for n in db.scalars(select(Novedad).where(Novedad.empleado_id == emp_id, Novedad.tipo == "LIC_VAC",
                                              Novedad.estado == "aprobada")):
        if (n.detalle or "").startswith(f"[{anio}]") or (not (n.detalle or "").startswith("[") and n.fecha.year == anio):
            total += D(n.cantidad)
    return total


def saldo_vacaciones(db: Session, emp: Empleado, anio: int) -> dict:
    if emp.fecha_ingreso is None:
        return {"anio": anio, "corresponden": 0, "gozados": "0", "solicitados": "0", "saldo": "0",
                "regla": "Falta la fecha de ingreso en el legajo: RRHH debe completarla."}
    corresponden = dias_vacaciones(emp.fecha_ingreso, anio)
    gozados = dias_vac_gozados(db, emp.id, anio)
    planificados = sum((D(n.cantidad) for n in db.scalars(select(Novedad).where(
        Novedad.empleado_id == emp.id, Novedad.tipo == "LIC_VAC", Novedad.estado == "pendiente",
        Novedad.fecha >= date(anio, 1, 1)))), Decimal(0))
    return {"anio": anio, "corresponden": corresponden, "gozados": str(gozados), "solicitados": str(planificados),
            "saldo": str(D(corresponden) - gozados - planificados),
            "regla": "LCT art. 150: 14 días (<5 años), 21 (5 a 10), 28 (10 a 20), 35 (>20). Días corridos."}


def advertencias_vacaciones(db: Session, emp: Empleado, desde: date, hasta: date) -> list[str]:
    avisos = []
    if (desde - date.today()).days < 45:
        avisos.append("LCT art. 154: las vacaciones se notifican con 45 días de anticipación.")
    if not (desde.month >= 10 or hasta.month <= 4):
        avisos.append("LCT art. 154: el período de otorgamiento es del 1/10 al 30/4 (fuera de ese período, "
                      "requiere acuerdo o autorización).")
    dias = (hasta - desde).days + 1
    saldo = Decimal(saldo_vacaciones(db, emp, desde.year)["saldo"])
    if dias > saldo:
        avisos.append(f"Pide {dias} días y el saldo es {saldo}.")
    if desde.isoweekday() != 1:
        avisos.append("LCT art. 151: las vacaciones deben comenzar un lunes (o el día hábil siguiente si es feriado).")
    superpuestos = db.scalars(select(Novedad).join(Empleado).where(
        Empleado.sucursal_id == emp.sucursal_id, Novedad.empleado_id != emp.id, Novedad.tipo == "LIC_VAC",
        Novedad.estado.in_(["aprobada", "pendiente"]), Novedad.fecha <= hasta,
        (Novedad.fecha_hasta.is_(None)) | (Novedad.fecha_hasta >= desde))).all()
    nombres = sorted({n.empleado.nombre_completo for n in superpuestos})
    if nombres:
        avisos.append("Se superpone en la sucursal con: " + ", ".join(nombres))
    return avisos


def gantt_vacaciones(db: Session, desde: date, hasta: date, visibles: set[int] | None) -> list[dict]:
    q = select(Novedad).where(Novedad.tipo.in_(["LIC_VAC", "LIC_ENF", "LIC_ESP"]),
                              Novedad.estado.in_(["aprobada", "pendiente"]), Novedad.fecha <= hasta,
                              (Novedad.fecha_hasta.is_(None)) | (Novedad.fecha_hasta >= desde))
    filas = []
    for n in db.scalars(q):
        if visibles is not None and n.empleado_id not in visibles:
            continue
        e = n.empleado
        filas.append({"novedad_id": n.id, "empleado_id": e.id, "nombre": e.nombre_completo, "legajo": e.legajo,
                      "sucursal_id": e.sucursal_id, "sucursal": e.sucursal.nombre, "tipo": n.tipo, "estado": n.estado,
                      "desde": n.fecha.isoformat(), "hasta": (n.fecha_hasta or n.fecha).isoformat()})
    return sorted(filas, key=lambda f: (f["sucursal"], f["nombre"], f["desde"]))


# ---------------------------------------------------------------- egreso

def calcular_egreso(db: Session, emp: Empleado, egreso: date, motivo: str = "despido_sin_causa",
                    preaviso_otorgado: bool = False) -> dict:
    """Con sólo la fecha de egreso arma toda la liquidación final con los datos del legajo y los recibos."""
    if emp.fecha_ingreso is None:
        from fastapi import HTTPException
        raise HTTPException(400, "Falta la fecha de ingreso en el legajo: completarla antes de calcular el egreso.")
    desde12 = (egreso.replace(day=1) - timedelta(days=330)).strftime("%Y-%m")
    hasta = egreso.strftime("%Y-%m")
    ult12 = _recibos_mensuales(db, emp.id, desde12, hasta)
    from .payroll.service import basico_vigente
    base_actual = basico_vigente(db, emp, hasta)
    anios = max(0, egreso.year - emp.fecha_ingreso.year - ((egreso.month, egreso.day) < (emp.fecha_ingreso.month,
                                                                                            emp.fecha_ingreso.day)))
    pct = D(emp.convenio.antiguedad_pct_anual) if emp.convenio else Decimal(0)
    pres = D(emp.convenio.presentismo_pct) if emp.convenio else Decimal(0)
    estimada = r2(base_actual * (1 + pct * anios / 100) * (1 + pres / 100))
    mejor_anual = max([_rem_habitual(r) for r, _ in ult12] + [estimada])
    rem_mes = _rem_habitual(ult12[-1][0]) if ult12 else estimada
    sem_ini = f"{egreso.year}-{'01' if egreso.month <= 6 else '07'}"
    sem = [_rem_habitual(r) for r, _ in _recibos_mensuales(db, emp.id, sem_ini, hasta)]
    mejor_sem = max(sem + [estimada])
    reglas = get_param(db, "egresos")
    datos = DatosEgreso(ingreso=emp.fecha_ingreso, egreso=egreso, mejor_remuneracion_anual=mejor_anual,
                        remuneracion_mensual=max(rem_mes, estimada), mejor_remuneracion_semestre=mejor_sem,
                        dias_vacaciones_gozados_anio=int(dias_vac_gozados(db, emp.id, egreso.year)), motivo=motivo,
                        preaviso_otorgado=preaviso_otorgado,
                        tope_245=D(reglas["topes_245"].get(emp.convenio.codigo)) if emp.convenio and
                        reglas.get("topes_245", {}).get(emp.convenio.codigo) else None,
                        periodo_prueba_meses=int(reglas.get("periodo_prueba_meses", 6)))
    res = liquidacion_final(datos)
    if not ult12:
        res.advertencias.append("Sin recibos en el sistema: la base se estimó con la escala vigente.")
    return {"empleado": emp.nombre_completo, "legajo": emp.legajo, "egreso": egreso.isoformat(), "motivo": motivo,
            "base_245": str(r2(mejor_anual)), "remuneracion_mensual": str(r2(datos.remuneracion_mensual)),
            "lineas": res.lineas, "total_remunerativo": str(res.remunerativo),
            "total_no_remunerativo": str(res.no_remunerativo), "total_bruto": str(res.neto),
            "advertencias": res.advertencias}
