import hashlib
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import AprobacionLiquidacion, ConciliacionPago, Liquidacion, Recibo, Usuario
from ..params import get_param
from ..payroll import bancos, exports, receipts, service
from ..security import (auditar, empleado_de, ids_a_cargo, ip_de, requiere, usuario_actual, verificar_totp)

router = APIRouter(prefix="/api/liquidaciones", tags=["liquidaciones"])


def _liq(db: Session, lid: int) -> Liquidacion:
    liq = db.get(Liquidacion, lid)
    if not liq:
        raise HTTPException(404, "Liquidación inexistente")
    return liq


def liq_dict(liq: Liquidacion, db: Session, detalle: bool = False) -> dict:
    tot = lambda campo: str(sum((Decimal(getattr(r, campo)) for r in liq.recibos), Decimal(0)))
    d = {"id": liq.id, "periodo": liq.periodo, "tipo": liq.tipo, "numero": liq.numero, "estado": liq.estado,
         "fecha_pago": liq.fecha_pago.isoformat() if liq.fecha_pago else None, "personas": len(liq.recibos),
         "remunerativo": tot("remunerativo"), "no_remunerativo": tot("no_remunerativo"), "descuentos": tot("descuentos"),
         "neto": tot("neto"), "contribuciones": tot("contribuciones"), "advertencias": liq.advertencias or [],
         "hash_cierre": liq.hash_cierre, "banco": liq.banco, "pago_estado": liq.pago_estado,
         "archivo_banco_ts": liq.archivo_banco_ts.isoformat() if liq.archivo_banco_ts else None}
    if detalle:
        d["por_sucursal"] = service.resumen_por_sucursal(liq)
        d["sucursales_pendientes"] = service.sucursales_pendientes(db, liq) if liq.estado == "CALCULADA" else []
        d["aprobaciones"] = [{"nivel": a.nivel, "sucursal_id": a.sucursal_id, "usuario": db.get(Usuario, a.usuario_id).email,
                              "decision": a.decision, "comentario": a.comentario, "total_neto": str(a.total_neto),
                              "ts": a.ts.isoformat()}
                             for a in db.scalars(select(AprobacionLiquidacion).where(
                                 AprobacionLiquidacion.liquidacion_id == liq.id).order_by(AprobacionLiquidacion.ts))]
        d["conciliaciones"] = [{"id": c.id, "fuente": c.fuente, "total_liquidado": str(c.total_liquidado),
                                "total_pagado": str(c.total_pagado), "diferencias": c.diferencias, "ts": c.ts.isoformat()}
                               for c in db.scalars(select(ConciliacionPago).where(
                                   ConciliacionPago.liquidacion_id == liq.id).order_by(ConciliacionPago.ts.desc()))]
    return d


def rec_dict(r: Recibo, liq: Liquidacion) -> dict:
    return {"id": r.id, "liquidacion_id": liq.id, "periodo": liq.periodo, "tipo": liq.tipo, "estado_liquidacion": liq.estado,
            "empleado_id": r.empleado_id, "legajo": r.snapshot.get("legajo"), "nombre": r.snapshot.get("nombre"),
            "sucursal": r.snapshot.get("sucursal"), "sucursal_id": r.snapshot.get("sucursal_id"),
            "remunerativo": str(r.remunerativo), "no_remunerativo": str(r.no_remunerativo),
            "descuentos": str(r.descuentos), "neto": str(r.neto), "contribuciones": str(r.contribuciones),
            "lineas": r.lineas, "pdf": bool(r.pdf_ruta), "codigo_verificacion": r.codigo_verificacion,
            "firma_directorio_por": r.firma_directorio_por, "conformidad": r.conformidad,
            "conformidad_ts": r.conformidad_ts.isoformat() if r.conformidad_ts else None,
            "observacion_empleado": r.observacion_empleado}


@router.get("")
def listar(u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")), db: Session = Depends(get_db)):
    return [liq_dict(l, db) for l in db.scalars(select(Liquidacion).order_by(Liquidacion.periodo.desc(),
                                                                           Liquidacion.creada.desc()))]


class NuevaIn(BaseModel):
    periodo: str
    tipo: str = "MENSUAL"
    fecha_pago: date | None = None
    banco: str | None = None


@router.post("")
def crear(datos: NuevaIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    periodo = service.periodo_valido(datos.periodo)
    if datos.tipo not in ("MENSUAL", "SAC"):
        raise HTTPException(400, "Tipo inválido")
    if datos.tipo == "SAC" and periodo[5:] not in ("06", "12"):
        raise HTTPException(400, "El SAC se liquida en junio y diciembre (LCT art. 122)")
    numero = (db.scalar(select(func.max(Liquidacion.numero)).where(Liquidacion.periodo == periodo,
                                                                   Liquidacion.tipo == datos.tipo)) or 0) + 1
    liq = Liquidacion(periodo=periodo, tipo=datos.tipo, numero=numero, fecha_pago=datos.fecha_pago, creada_por=u.id,
                      banco=datos.banco or get_param(db, "bancos").get("predeterminado", "galicia"))
    db.add(liq)
    db.flush()
    auditar(db, u, "alta_liquidacion", "liquidacion", liq.id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return liq_dict(liq, db)


@router.post("/{lid}/calcular")
def calcular(lid: int, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    liq = service.calcular(db, _liq(db, lid))
    auditar(db, u, "calcular_liquidacion", "liquidacion", lid, despues={"personas": len(liq.recibos)}, ip=ip_de(request))
    db.commit()
    return liq_dict(liq, db, detalle=True)


@router.get("/{lid}")
def detalle(lid: int, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")), db: Session = Depends(get_db)):
    return liq_dict(_liq(db, lid), db, detalle=True)


@router.get("/{lid}/recibos")
def recibos(lid: int, u: Usuario = Depends(requiere("gerente", "rrhh", "direccion")), db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    visibles = ids_a_cargo(db, u)
    return [rec_dict(r, liq) for r in sorted(liq.recibos, key=lambda x: x.snapshot.get("legajo", ""))
            if visibles is None or r.empleado_id in visibles]


class GerenciaIn(BaseModel):
    sucursal_id: int
    aprobar: bool = True
    comentario: str = ""


@router.post("/{lid}/gerencia")
def aprobar_gerencia(lid: int, datos: GerenciaIn, request: Request, u: Usuario = Depends(requiere("gerente")),
                     db: Session = Depends(get_db)):
    liq = service.aprobar_gerencia(db, _liq(db, lid), datos.sucursal_id, u, datos.aprobar, datos.comentario)
    auditar(db, u, "aprobacion_gerencia", "liquidacion", lid, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return liq_dict(liq, db, detalle=True)


class AvanceIn(BaseModel):
    destino: str
    totp: str | None = None
    comentario: str = ""


@router.post("/{lid}/avanzar")
def avanzar(lid: int, datos: AvanceIn, request: Request, u: Usuario = Depends(requiere("rrhh", "direccion")),
            db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    if datos.destino in ("FIRMADA_DIRECCION", "APROBADA_RRHH") and u.totp_activo and not verificar_totp(u, datos.totp):
        raise HTTPException(401, "Confirme la firma con el código de su app de autenticación")
    liq = service.avanzar(db, liq, datos.destino, u, datos.comentario)
    if liq.estado == "FIRMADA_DIRECCION":
        deposito = get_param(db, "ultimo_deposito_aportes")
        firmante = f"Dirección: {u.empleado.nombre_completo if u.empleado else u.email}"
        carpeta = settings.storage_dir / "recibos" / liq.periodo
        for r in liq.recibos:
            receipts.emitir(r, liq, deposito, firmante, liq.firmada_direccion_ts, carpeta)
        from ..contabilidad import proponer_devengamiento
        proponer_devengamiento(db, liq)  # queda para aprobación contable antes de ir a Clarion
    auditar(db, u, f"liquidacion_{datos.destino.lower()}", "liquidacion", lid, despues={"comentario": datos.comentario},
            ip=ip_de(request))
    db.commit()
    return liq_dict(liq, db, detalle=True)


@router.get("/{lid}/exportar")
def exportar(lid: int, request: Request, u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    if service.ORDEN[liq.estado] < service.ORDEN["APROBADA_RRHH"]:
        raise HTTPException(409, "Los archivos se exportan con la liquidación aprobada por RRHH")
    contenido, _ = exports.paquete_zip(liq, get_param(db, "cuentas_contables"))
    auditar(db, u, "exportar_liquidacion", "liquidacion", lid, ip=ip_de(request))
    db.commit()
    return Response(contenido, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="liquidacion_{liq.periodo}_{liq.tipo}_{liq.numero}.zip"'})


@router.get("/{lid}/asiento")
def asiento(lid: int, u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    lineas, avisos = exports.asiento_lineas(liq, get_param(db, "cuentas_contables"))
    return {"fecha": liq.fecha_pago.isoformat() if liq.fecha_pago else None, "avisos": avisos,
            "lineas": [{**l, "debe": str(l["debe"]), "haber": str(l["haber"])} for l in lineas],
            "total_debe": str(sum((l["debe"] for l in lineas), Decimal(0))),
            "total_haber": str(sum((l["haber"] for l in lineas), Decimal(0)))}


# ---------------------------------------------------------------- banco: archivo de pago y conciliación

@router.get("/{lid}/archivo-banco")
def archivo_banco(lid: int, request: Request, banco: str | None = None, u: Usuario = Depends(requiere("rrhh")),
                  db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    if service.ORDEN[liq.estado] < service.ORDEN["FIRMADA_DIRECCION"]:
        raise HTTPException(409, "El archivo del banco se genera recién con la firma de la Dirección")
    conf = get_param(db, "bancos")
    clave = banco or liq.banco
    plantilla = conf["plantillas"].get(clave)
    if not plantilla:
        raise HTTPException(404, "Banco sin plantilla")
    contenido, avisos = bancos.generar_archivo(liq, plantilla)
    liq.banco, liq.archivo_banco_sha256 = clave, hashlib.sha256(contenido).hexdigest()
    liq.archivo_banco_ts, liq.pago_estado = datetime.now(timezone.utc), "enviado"
    db.add(AprobacionLiquidacion(liquidacion_id=liq.id, nivel="BANCO", usuario_id=u.id, decision="aprobada",
                                 comentario=f"Archivo {clave} generado. " + " ".join(avisos)[:400],
                                 total_neto=sum((Decimal(r.neto) for r in liq.recibos if Decimal(r.neto) > 0), Decimal(0))))
    auditar(db, u, "archivo_banco", "liquidacion", lid, despues={"banco": clave, "sha256": liq.archivo_banco_sha256,
                                                                 "avisos": avisos}, ip=ip_de(request))
    db.commit()
    return Response(contenido, media_type="text/plain", headers={
        "Content-Disposition": f'attachment; filename="haberes_{liq.periodo}_{clave}.{plantilla.get("extension", "txt")}"',
        "X-Avisos": "; ".join(avisos)[:900].encode("latin-1", "replace").decode("latin-1")})


@router.get("/bancos/plantillas")
def plantillas(u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    conf = get_param(db, "bancos")
    return {"predeterminado": conf.get("predeterminado"),
            "plantillas": [{"clave": k, "nombre": v["nombre"], "validado": v.get("validado", False)}
                           for k, v in conf["plantillas"].items()]}


def _guardar_conciliacion(db, liq, u, fuente, sha, res, request) -> dict:
    c = ConciliacionPago(liquidacion_id=liq.id, fuente=fuente, archivo_sha256=sha, total_liquidado=res["total_liquidado"],
                         total_pagado=res["total_pagado"], diferencias=res["diferencias"], detalle=res["detalle"],
                         usuario_id=u.id)
    db.add(c)
    liq.pago_estado = "conciliado" if res["diferencias"] == 0 else "con_diferencias"
    if res["diferencias"] == 0 and res["total_pagado"]:
        from ..contabilidad import proponer_pago
        proponer_pago(db, liq, res["total_pagado"])
    auditar(db, u, "conciliacion_pago", "liquidacion", liq.id,
            despues={"fuente": fuente, "diferencias": res["diferencias"], "total_pagado": res["total_pagado"]},
            ip=ip_de(request))
    db.commit()
    return {**res, "total_liquidado": str(res["total_liquidado"]), "total_pagado": str(res["total_pagado"]),
            "pago_estado": liq.pago_estado}


@router.post("/{lid}/conciliar")
async def conciliar_extracto(lid: int, request: Request, archivo: UploadFile = File(...), fuente: str = Form("extracto"),
                             u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    contenido = await archivo.read()
    res = bancos.conciliar(liq, bancos.leer_movimientos(contenido))
    return _guardar_conciliacion(db, liq, u, fuente, hashlib.sha256(contenido).hexdigest(), res, request)


@router.post("/{lid}/conciliar-clarion")
def conciliar_clarion(lid: int, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    liq = _liq(db, lid)
    cta = get_param(db, "bancos").get("clarion_cuenta_sueldos", {})
    movs = bancos.movimientos_clarion(liq, int(cta.get("id_banco", 3)), int(cta.get("id_cta", 1)))
    if movs is None:
        raise HTTPException(409, "Falta configurar CLARION_DSN o la fecha de pago")
    return _guardar_conciliacion(db, liq, u, "clarion", "", bancos.conciliar(liq, movs), request)


@router.get("/conciliaciones/{cid}")
def ver_conciliacion(cid: int, u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    c = db.get(ConciliacionPago, cid)
    if not c:
        raise HTTPException(404, "Conciliación inexistente")
    return {"id": c.id, "fuente": c.fuente, "total_liquidado": str(c.total_liquidado), "total_pagado": str(c.total_pagado),
            "diferencias": c.diferencias, "detalle": c.detalle, "ts": c.ts.isoformat()}


# ---------------------------------------------------------------- recibos del empleado

@router.get("/recibos/mios")
def mis_recibos(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    emp = empleado_de(u)
    filas = db.execute(select(Recibo, Liquidacion).join(Liquidacion).where(
        Recibo.empleado_id == emp.id, Liquidacion.estado.in_(["FIRMADA_DIRECCION", "CERRADA"]))
        .order_by(Liquidacion.periodo.desc())).all()
    return [rec_dict(r, l) for r, l in filas]


@router.get("/recibos/{rid}/pdf")
def recibo_pdf(rid: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    r = db.get(Recibo, rid)
    if not r:
        raise HTTPException(404, "Recibo inexistente")
    visibles = ids_a_cargo(db, u)
    if visibles is not None and r.empleado_id not in visibles:
        raise HTTPException(403, "Sin acceso")
    if r.pdf_ruta:
        pdf = Path(r.pdf_ruta).read_bytes()
    else:  # borrador sin firmar (vista previa para RRHH)
        if u.rol not in ("rrhh", "admin", "direccion", "gerente"):
            raise HTTPException(409, "El recibo todavía no está firmado")
        pdf = receipts.generar_pdf(r, r.liquidacion, get_param(db, "ultimo_deposito_aportes"), None, None)
    auditar(db, u, "lectura_recibo", "recibo", rid, ip=ip_de(request))
    db.commit()
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="recibo_{r.snapshot["legajo"]}_{r.liquidacion.periodo}.pdf"'})


class ConformidadIn(BaseModel):
    conforme: bool = True
    observacion: str = ""
    password: str


@router.post("/recibos/{rid}/conformidad")
def conformidad(rid: int, datos: ConformidadIn, request: Request, u: Usuario = Depends(usuario_actual),
                db: Session = Depends(get_db)):
    from ..security import verify_password
    r = db.get(Recibo, rid)
    if not r or r.empleado_id != u.empleado_id or not r.pdf_ruta:
        raise HTTPException(404, "Recibo inexistente")
    if r.conformidad:
        raise HTTPException(409, "El recibo ya fue firmado")
    if not verify_password(datos.password, u.password_hash):
        raise HTTPException(401, "Clave incorrecta: la firma requiere su clave")
    if not datos.conforme and len(datos.observacion.strip()) < 5:
        raise HTTPException(400, "Indique el motivo de la disconformidad")
    r.conformidad = "FIRMADO" if datos.conforme else "DISCONFORME"
    r.conformidad_ts, r.conformidad_ip = datetime.now(timezone.utc), ip_de(request)
    r.observacion_empleado = datos.observacion[:500]
    auditar(db, u, "conformidad_recibo", "recibo", rid, despues={"conformidad": r.conformidad, "pdf_sha256": r.pdf_sha256},
            ip=ip_de(request))
    db.commit()
    return rec_dict(r, r.liquidacion)


