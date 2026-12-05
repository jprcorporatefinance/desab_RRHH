"""Orquestación de la liquidación sobre la base de datos (estados, acumulados, cierre)."""
import hashlib
import json
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ConceptoConvenio, Empleado, Liquidacion, Novedad, Recibo, Usuario
from ..params import CON_VIGENCIA, get_param, valor_vigente, vigencia_de
from .engine import (AcumuladoGanancias, ConceptoCalc, DatosEmpleado, NovedadCalc, D, dias_trabajables,
                     liquidar_mensual, liquidar_sac)

ORDEN = {"BORRADOR": 0, "CALCULADA": 1, "APROBADA_GERENCIAS": 2, "APROBADA_RRHH": 3, "FIRMADA_DIRECCION": 4,
         "CERRADA": 5}


def _params(db: Session, periodo: str | None = None) -> dict:
    """Parámetros legales vigentes en el período (cada uno con su propia tabla de vigencias)."""
    return {k: valor_vigente(get_param(db, k), periodo) for k in CON_VIGENCIA}


def _vigencias_aplicadas(db: Session, periodo: str) -> dict:
    return {k: vigencia_de(get_param(db, k), periodo) for k in CON_VIGENCIA}


def basico_vigente(db: Session | None, e: Empleado, periodo: str | None) -> Decimal:
    """Sueldo fuera de convenio, o la escala vigente de la categoría al último día del período."""
    if e.sueldo_fuera_convenio is not None:
        return D(e.sueldo_fuera_convenio)
    if not e.categoria:
        return Decimal("0")
    if db is not None and periodo:
        from .paritarias import escala_vigente
        fin = _rangos_mes(periodo)[1]
        vig = escala_vigente(db, e.categoria_id, date.fromordinal(fin.toordinal() - 1))
        if vig is not None:
            return vig
    return D(e.categoria.basico)


def conceptos_convenio(db: Session, e: Empleado, periodo: str) -> list[ConceptoCalc]:
    if not e.convenio_id:
        return []
    inicio, fin = _rangos_mes(periodo)
    filas = db.scalars(select(ConceptoConvenio).where(
        ConceptoConvenio.convenio_id == e.convenio_id, ConceptoConvenio.activo,
        (ConceptoConvenio.vigente_desde.is_(None)) | (ConceptoConvenio.vigente_desde < fin),
        (ConceptoConvenio.vigente_hasta.is_(None)) | (ConceptoConvenio.vigente_hasta >= inicio)))
    return [ConceptoCalc(c.codigo, c.nombre, c.tipo, c.formula, c.condicion, c.base_legal) for c in filas]


def datos_empleado(e: Empleado, db: Session | None = None, periodo: str | None = None) -> DatosEmpleado:
    conv = e.convenio
    basico = basico_vigente(db, e, periodo)
    return DatosEmpleado(
        legajo=e.legajo, ingreso=e.fecha_ingreso, egreso=e.fecha_egreso, basico=D(basico),
        jornada_mensual=D(conv.jornada_mensual_horas) if conv else Decimal("200"),
        antiguedad_pct_anual=D(conv.antiguedad_pct_anual) if conv else Decimal("0"),
        presentismo_pct=D(conv.presentismo_pct) if conv else Decimal("0"),
        aporte_sindical_pct=D(conv.aporte_sindical_pct) if conv else Decimal("0"),
        cuota_solidaria_pct=D(conv.cuota_solidaria_pct) if conv else Decimal("0"),
        conyuge=e.conyuge, hijos=e.hijos)


def snapshot_empleado(e: Empleado, datos: DatosEmpleado | None = None, periodo: str | None = None) -> dict:
    extra = {}
    if datos is not None and periodo:
        from .engine import anios_antiguedad, _fin_de_mes
        extra = {"basico_mensual": str(datos.basico), "antiguedad_pct": str(datos.antiguedad_pct_anual),
                 "presentismo_pct": str(datos.presentismo_pct),
                 "antiguedad_anios": anios_antiguedad(e.fecha_ingreso, _fin_de_mes(periodo))}
    return {**extra, "categoria_id": e.categoria_id,"legajo": e.legajo, "nombre": e.nombre_completo, "cuil": e.cuil, "ingreso": e.fecha_ingreso.isoformat(),
            "sucursal_id": e.sucursal_id, "sucursal": e.sucursal.nombre if e.sucursal else "",
            "negocio": e.sucursal.negocio if e.sucursal else "",
            "puesto": e.puesto.nombre if e.puesto else "", "convenio": e.convenio.nombre if e.convenio else "Fuera de convenio",
            "categoria": e.categoria.nombre if e.categoria else "", "cbu": e.cbu, "obra_social": e.obra_social,
            "obra_social_codigo": e.obra_social_codigo, "conyuge": e.conyuge, "hijos": e.hijos,
            "sindicato": e.convenio.sindicato if e.convenio else ""}


def _acumulado(db: Session, empleado_id: int, liq: Liquidacion) -> AcumuladoGanancias:
    anio = liq.periodo[:4]
    previos = db.execute(
        select(Recibo, Liquidacion).join(Liquidacion).where(
            Recibo.empleado_id == empleado_id, Liquidacion.id != liq.id, Liquidacion.periodo.like(f"{anio}-%"),
            Liquidacion.estado.in_(["CALCULADA", "APROBADA_GERENCIAS", "APROBADA_RRHH", "FIRMADA_DIRECCION", "CERRADA"]),
            Liquidacion.periodo <= liq.periodo, Liquidacion.creada < (liq.creada or datetime.now(timezone.utc)))
        .order_by(Liquidacion.periodo.desc(), Liquidacion.creada.desc())).first()
    if not previos:
        return AcumuladoGanancias()
    rec = previos[0]
    return AcumuladoGanancias(ganancia_neta=D(rec.ganancia_neta_acumulada), retenido=D(rec.ganancias_retenido_acumulado))


def _rangos_mes(periodo: str) -> tuple[date, date]:
    anio, mes = map(int, periodo.split("-"))
    inicio = date(anio, mes, 1)
    fin = date(anio + (mes == 12), 1 if mes == 12 else mes + 1, 1)
    return inicio, fin


def empleados_del_periodo(db: Session, periodo: str) -> list[Empleado]:
    inicio, fin = _rangos_mes(periodo)
    return list(db.scalars(select(Empleado).where(
        Empleado.fecha_ingreso < fin,
        (Empleado.fecha_egreso.is_(None)) | (Empleado.fecha_egreso >= inicio)).order_by(Empleado.legajo)))


def calcular(db: Session, liq: Liquidacion) -> Liquidacion:
    if ORDEN[liq.estado] >= ORDEN["APROBADA_GERENCIAS"]:
        raise HTTPException(409, "La liquidación ya fue aprobada; no se puede recalcular.")
    from ..models import AprobacionLiquidacion
    for a in db.scalars(select(AprobacionLiquidacion).where(AprobacionLiquidacion.liquidacion_id == liq.id)):
        db.delete(a)  # un recálculo invalida las aprobaciones de gerencia previas
    params = _params(db, liq.periodo)
    inicio, fin = _rangos_mes(liq.periodo)
    # libera las novedades tomadas por un cálculo anterior de esta misma liquidación
    for n in db.scalars(select(Novedad).where(Novedad.liquidacion_id == liq.id)):
        n.liquidacion_id = None
    for r in list(liq.recibos):
        db.delete(r)
    db.flush()

    advertencias: list[str] = []
    for clave, v in _vigencias_aplicadas(db, liq.periodo).items():
        if v and v.get("anterior_a_toda_vigencia"):
            advertencias.append(f"Parámetro {clave}: no hay vigencia para {liq.periodo}; se usó la primera ({v['desde']}).")
    if not (params.get("topes") or {}).get("base_maxima"):
        advertencias.append("Topes de la base imponible (ANSES) sin cargar para el período: los aportes se calcularon sin tope.")
    pendientes = db.scalar(select(Novedad.id).where(Novedad.estado == "pendiente", Novedad.fecha >= inicio,
                                                    Novedad.fecha < fin).limit(1))
    if pendientes and liq.tipo == "MENSUAL":
        advertencias.append("Hay novedades pendientes de aprobación en el período: no se incluyeron.")

    def _resumen(legajos: list[str], motivo: str) -> None:
        if legajos:
            muestra = ", ".join(legajos[:8]) + (f" y {len(legajos) - 8} más" if len(legajos) > 8 else "")
            advertencias.append(f"{len(legajos)} legajo(s) {motivo}: no se liquidaron ({muestra}). "
                                "Completarlos en Personas y legajos.")
    _resumen([e.legajo for e in db.scalars(select(Empleado).where(Empleado.activo, Empleado.fecha_ingreso.is_(None))
                                          .order_by(Empleado.legajo))], "sin fecha de ingreso")
    sin_cuil: list[str] = []
    for emp in empleados_del_periodo(db, liq.periodo):
        if not emp.cuil:
            sin_cuil.append(emp.legajo)
            continue
        datos = datos_empleado(emp, db, liq.periodo)
        if datos.basico <= 0:
            advertencias.append(f"Legajo {emp.legajo}: sin básico (categoría o sueldo fuera de convenio).")
            continue
        acum = _acumulado(db, emp.id, liq)
        if liq.tipo == "SAC":
            res = _calcular_sac(db, emp, datos, liq, params, acum)
            novs = []
        else:
            novs = list(db.scalars(select(Novedad).where(
                Novedad.empleado_id == emp.id, Novedad.estado == "aprobada", Novedad.fecha >= inicio,
                Novedad.fecha < fin, Novedad.liquidacion_id.is_(None))))
            res = liquidar_mensual(datos, liq.periodo, [NovedadCalc(n.tipo, D(n.cantidad), D(n.importe), n.detalle)
                                                        for n in novs], params, acum, conceptos_convenio(db, emp, liq.periodo))
        if not res.lineas:
            advertencias.extend(res.advertencias)
            continue
        for n in novs:
            n.liquidacion_id = liq.id
        advertencias.extend(res.advertencias)
        db.add(Recibo(liquidacion_id=liq.id, empleado_id=emp.id, remunerativo=res.remunerativo,
                      no_remunerativo=res.no_remunerativo, descuentos=res.descuentos, neto=res.neto,
                      contribuciones=res.contribuciones, ganancia_neta_acumulada=res.ganancia_neta_acumulada,
                      ganancias_retenido_acumulado=res.ganancias_retenido_acumulado, lineas=res.lineas,
                      snapshot=snapshot_empleado(emp, datos, liq.periodo), codigo_verificacion=secrets.token_hex(8)))
    _resumen(sin_cuil, "sin CUIL")
    liq.estado = "CALCULADA"
    liq.advertencias = sorted(set(advertencias))
    db.flush()
    db.refresh(liq)
    return liq


def _calcular_sac(db, emp, datos, liq, params, acum):
    anio, mes = map(int, liq.periodo.split("-"))
    meses = [f"{anio}-{m:02d}" for m in (range(1, 7) if mes <= 6 else range(7, 13))]
    rems = db.scalars(select(Recibo.remunerativo).join(Liquidacion).where(
        Recibo.empleado_id == emp.id, Liquidacion.tipo == "MENSUAL", Liquidacion.periodo.in_(meses),
        Liquidacion.estado.in_(["APROBADA_GERENCIAS", "APROBADA_RRHH", "FIRMADA_DIRECCION", "CERRADA"]))).all()
    dias = sum(dias_trabajables(datos, p) for p in meses)
    return liquidar_sac(datos, liq.periodo, [D(x) for x in rems], dias, params, acum)


def hash_liquidacion(liq: Liquidacion) -> str:
    cuerpo = [{"empleado": r.empleado_id, "neto": str(r.neto), "lineas": r.lineas, "pdf": r.pdf_sha256}
              for r in sorted(liq.recibos, key=lambda x: x.empleado_id)]
    return hashlib.sha256(json.dumps([liq.periodo, liq.tipo, liq.numero, cuerpo], sort_keys=True).encode()).hexdigest()


def sucursales_pendientes(db: Session, liq: Liquidacion) -> list[int]:
    from ..models import AprobacionLiquidacion
    todas = {r.snapshot.get("sucursal_id") for r in liq.recibos}
    aprobadas = set(db.scalars(select(AprobacionLiquidacion.sucursal_id).where(
        AprobacionLiquidacion.liquidacion_id == liq.id, AprobacionLiquidacion.nivel == "GERENCIA",
        AprobacionLiquidacion.decision == "aprobada")))
    return sorted(s for s in todas - aprobadas if s is not None)


def aprobar_gerencia(db: Session, liq: Liquidacion, sucursal_id: int, usuario: Usuario, aprobar: bool,
                     comentario: str) -> Liquidacion:
    """Primer nivel: cada gerente controla y aprueba (u observa) los recibos de sus sucursales."""
    from ..models import AprobacionLiquidacion
    if liq.estado != "CALCULADA":
        raise HTTPException(409, "Sólo se aprueba por gerencia una liquidación calculada.")
    if usuario.rol == "gerente" and sucursal_id not in (usuario.sucursales_gerencia or []):
        raise HTTPException(403, "Esa sucursal no está a su cargo.")
    if usuario.rol not in ("gerente", "admin"):
        raise HTTPException(403, "La aprobación de este nivel corresponde a la gerencia.")
    if not aprobar and len(comentario.strip()) < 5:
        raise HTTPException(400, "Indique la observación.")
    total = sum((D(r.neto) for r in liq.recibos if r.snapshot.get("sucursal_id") == sucursal_id), Decimal(0))
    db.add(AprobacionLiquidacion(liquidacion_id=liq.id, nivel="GERENCIA", sucursal_id=sucursal_id,
                                 usuario_id=usuario.id, decision="aprobada" if aprobar else "observada",
                                 comentario=comentario[:500], total_neto=total))
    db.flush()
    if aprobar and not sucursales_pendientes(db, liq):
        liq.estado = "APROBADA_GERENCIAS"
    return liq


def avanzar(db: Session, liq: Liquidacion, destino: str, usuario: Usuario, comentario: str = "") -> Liquidacion:
    from ..models import AprobacionLiquidacion
    actual = ORDEN[liq.estado]
    if ORDEN[destino] != actual + 1 or destino == "APROBADA_GERENCIAS":
        raise HTTPException(409, f"No se puede pasar de {liq.estado} a {destino}.")
    momento = datetime.now(timezone.utc)
    nivel = None
    if destino == "APROBADA_RRHH":
        if usuario.rol not in ("rrhh", "admin"):
            raise HTTPException(403, "Este control lo hace RRHH / Administración.")
        liq.aprobada_rrhh_por, liq.aprobada_rrhh_ts, nivel = usuario.id, momento, "RRHH"
    elif destino == "FIRMADA_DIRECCION":
        if usuario.rol not in ("direccion", "admin"):
            raise HTTPException(403, "Sólo la Dirección firma la liquidación.")
        if usuario.id == liq.aprobada_rrhh_por:
            raise HTTPException(409, "Quien aprobó en RRHH no puede firmar por la Dirección (control por oposición).")
        liq.firmada_direccion_por, liq.firmada_direccion_ts, nivel = usuario.id, momento, "DIRECCION"
    elif destino == "CERRADA":
        liq.hash_cierre = hash_liquidacion(liq)
    if nivel:
        db.add(AprobacionLiquidacion(liquidacion_id=liq.id, nivel=nivel, usuario_id=usuario.id, decision="aprobada",
                                     comentario=comentario[:500],
                                     total_neto=sum((D(r.neto) for r in liq.recibos), Decimal(0))))
    liq.estado = destino
    db.flush()
    return liq


def periodo_valido(periodo: str) -> str:
    try:
        anio, mes = map(int, periodo.split("-"))
        assert 2000 < anio < 2100 and 1 <= mes <= 12
    except Exception:
        raise HTTPException(400, "Período inválido (formato AAAA-MM).")
    return f"{anio}-{mes:02d}"


def resumen_por_sucursal(liq: Liquidacion) -> list[dict]:
    totales: dict[int, dict] = {}
    for r in liq.recibos:
        s = r.snapshot.get("sucursal_id")
        t = totales.setdefault(s, {"sucursal_id": s, "sucursal": r.snapshot.get("sucursal"), "personas": 0,
                                   "remunerativo": Decimal(0), "no_remunerativo": Decimal(0), "neto": Decimal(0),
                                   "contribuciones": Decimal(0)})
        t["personas"] += 1
        for k in ("remunerativo", "no_remunerativo", "neto", "contribuciones"):
            t[k] += D(getattr(r, k))
    return [{**t, **{k: str(t[k]) for k in ("remunerativo", "no_remunerativo", "neto", "contribuciones")},
             "costo_total": str(t["remunerativo"] + t["no_remunerativo"] + t["contribuciones"])}
            for t in sorted(totales.values(), key=lambda x: x["sucursal_id"] or 0)]


