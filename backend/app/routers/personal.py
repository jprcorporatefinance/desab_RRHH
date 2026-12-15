import hashlib
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pyotp
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..feriados import calendario
from ..models import (ActualizacionConvenio, Auditoria, Categoria, ConceptoConvenio, Convenio, Dispositivo,
                      DocumentoConvenio, DocumentoLegajo, Empleado, EscalaSalarial, Evaluacion, Liquidacion,
                      Novedad, Parametro, Puesto, ROLES, Recibo, Sucursal, Usuario)
from ..params import DEFAULTS, get_param, validar_vigencias
from ..payroll import paritarias
from ..payroll.formulas import VARIABLES_DOC, FormulaInvalida, validar
from ..rrhh import calcular_egreso, saldo_vacaciones
from ..security import (a_dict, auditar, cifrar, descifrar, hash_password, ids_a_cargo, ip_de, requiere,
                        usuario_actual, verificar_acceso_empleado, verificar_cadena_auditoria)

router = APIRouter(prefix="/api", tags=["personal"])

CAMPOS_EMP = ["legajo", "apellido", "nombre", "cuil", "email", "telefono", "fecha_ingreso", "fecha_egreso", "fecha_nacimiento",
              "sucursal_id", "puesto_id", "convenio_id", "categoria_id", "sueldo_fuera_convenio", "jefe_id", "cbu",
              "obra_social", "obra_social_codigo", "horario_entrada", "horario_salida", "dias_laborables", "conyuge",
              "hijos", "clarion_usuario_id", "clarion_vendedor_id", "activo"]


def emp_dict(e: Empleado, completo: bool = False) -> dict:
    d = {c: getattr(e, c) for c in CAMPOS_EMP}
    d.update({"id": e.id, "nombre_completo": e.nombre_completo, "sucursal": e.sucursal.nombre if e.sucursal else "",
              "negocio": e.sucursal.negocio if e.sucursal else "", "puesto": e.puesto.nombre if e.puesto else "",
              "convenio": e.convenio.nombre if e.convenio else "", "categoria": e.categoria.nombre if e.categoria else ""})
    for k in ("fecha_ingreso", "fecha_egreso", "fecha_nacimiento"):
        d[k] = d[k].isoformat() if d[k] else None
    d["sueldo_fuera_convenio"] = str(d["sueldo_fuera_convenio"]) if d["sueldo_fuera_convenio"] is not None else None
    if not completo:
        d.pop("cbu")
    return d


# ---------------------------------------------------------------- sucursales

class SucursalIn(BaseModel):
    id: int
    nombre: str
    localidad: str = ""
    provincia: str = ""
    negocio: str = "Insumos"
    lat: float | None = None
    lon: float | None = None
    radio_m: int = 250
    activa: bool = True


@router.get("/sucursales")
def sucursales(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [a_dict(s, ["id", "nombre", "localidad", "provincia", "negocio", "lat", "lon", "radio_m", "activa"])
            for s in db.scalars(select(Sucursal).order_by(Sucursal.nombre))]


@router.put("/sucursales/{sid}")
def guardar_sucursal(sid: int, datos: SucursalIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                     db: Session = Depends(get_db)):
    s = db.get(Sucursal, sid)
    antes = a_dict(s, list(SucursalIn.model_fields)) if s else None
    if s is None:
        s = Sucursal(id=sid, qr_secret=pyotp.random_base32())
        db.add(s)
    for k, v in datos.model_dump(exclude={"id"}).items():
        setattr(s, k, v)
    auditar(db, u, "guardar_sucursal", "sucursal", sid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- convenios, escalas, conceptos

@router.get("/convenios")
def convenios(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    out = []
    hoy = date.today()
    for c in db.scalars(select(Convenio).order_by(Convenio.nombre)):
        cats = []
        for cat in c.categorias:
            vig = paritarias.escala_vigente(db, cat.id, hoy)
            cats.append({"id": cat.id, "nombre": cat.nombre, "basico": str(vig if vig is not None else cat.basico)})
        out.append({**a_dict(c, ["id", "codigo", "nombre", "sindicato"]),
                    **{k: str(getattr(c, k)) for k in ("jornada_mensual_horas", "antiguedad_pct_anual",
                                                       "presentismo_pct", "aporte_sindical_pct", "cuota_solidaria_pct")},
                    "categorias": cats})
    return out


class ConvenioIn(BaseModel):
    codigo: str
    nombre: str
    sindicato: str = ""
    jornada_mensual_horas: Decimal = Decimal(200)
    antiguedad_pct_anual: Decimal = Decimal(1)
    presentismo_pct: Decimal = Decimal(0)
    aporte_sindical_pct: Decimal = Decimal(0)
    cuota_solidaria_pct: Decimal = Decimal(0)


@router.post("/convenios")
def crear_convenio(datos: ConvenioIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    c = Convenio(**datos.model_dump())
    db.add(c)
    db.flush()
    auditar(db, u, "alta_convenio", "convenio", c.id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": c.id}


@router.put("/convenios/{cid}")
def editar_convenio(cid: int, datos: ConvenioIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                    db: Session = Depends(get_db)):
    c = db.get(Convenio, cid)
    if not c:
        raise HTTPException(404, "Convenio inexistente")
    antes = a_dict(c, list(ConvenioIn.model_fields))
    for k, v in datos.model_dump().items():
        setattr(c, k, v)
    auditar(db, u, "editar_convenio", "convenio", cid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return {"ok": True}


class CategoriaIn(BaseModel):
    nombre: str
    basico: Decimal
    vigente_desde: date


@router.post("/convenios/{cid}/categorias")
def crear_categoria(cid: int, datos: CategoriaIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                    db: Session = Depends(get_db)):
    cat = Categoria(convenio_id=cid, nombre=datos.nombre, basico=datos.basico, vigente_desde=datos.vigente_desde)
    db.add(cat)
    db.flush()
    db.add(EscalaSalarial(categoria_id=cat.id, vigente_desde=datos.vigente_desde, basico=datos.basico))
    auditar(db, u, "alta_categoria", "categoria", cat.id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": cat.id}


@router.get("/convenios/{cid}/escalas")
def escalas(cid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    filas = db.execute(select(EscalaSalarial, Categoria).join(Categoria).where(Categoria.convenio_id == cid)
                       .order_by(Categoria.nombre, EscalaSalarial.vigente_desde)).all()
    return [{"categoria_id": c.id, "categoria": c.nombre, "vigente_desde": e.vigente_desde.isoformat(),
             "basico": str(e.basico), "documento_id": e.documento_id} for e, c in filas]


class ConceptoIn(BaseModel):
    codigo: str
    nombre: str
    tipo: str
    formula: str
    condicion: str = ""
    base_legal: str = ""
    vigente_desde: date | None = None
    vigente_hasta: date | None = None
    activo: bool = True


@router.get("/convenios/{cid}/conceptos")
def conceptos(cid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [{**a_dict(c, ["id", "codigo", "nombre", "tipo", "formula", "condicion", "base_legal", "activo"]),
             "vigente_desde": c.vigente_desde.isoformat() if c.vigente_desde else None,
             "vigente_hasta": c.vigente_hasta.isoformat() if c.vigente_hasta else None}
            for c in db.scalars(select(ConceptoConvenio).where(ConceptoConvenio.convenio_id == cid)
                                .order_by(ConceptoConvenio.codigo))]


@router.get("/formulas/variables")
def variables():
    return {"variables": VARIABLES_DOC, "funciones": ["si(condicion, valor_si, valor_no)", "min(a, b)", "max(a, b)",
                                                      "redondear(x, decimales)", "abs(x)"]}


def _validar_concepto(datos: ConceptoIn):
    if datos.tipo not in ("REM", "NOREM", "DESC"):
        raise HTTPException(400, "Tipo inválido (REM, NOREM o DESC)")
    try:
        validar(datos.formula)
        if datos.condicion:
            validar(datos.condicion)
    except FormulaInvalida as e:
        raise HTTPException(400, f"Fórmula inválida: {e}")


@router.post("/convenios/{cid}/conceptos")
def crear_concepto(cid: int, datos: ConceptoIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                   db: Session = Depends(get_db)):
    _validar_concepto(datos)
    c = ConceptoConvenio(convenio_id=cid, **datos.model_dump())
    db.add(c)
    db.flush()
    auditar(db, u, "alta_concepto", "concepto", c.id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": c.id}


@router.put("/conceptos/{kid}")
def editar_concepto(kid: int, datos: ConceptoIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                    db: Session = Depends(get_db)):
    _validar_concepto(datos)
    c = db.get(ConceptoConvenio, kid)
    if not c:
        raise HTTPException(404, "Concepto inexistente")
    antes = a_dict(c, list(ConceptoIn.model_fields))
    for k, v in datos.model_dump().items():
        setattr(c, k, v)
    auditar(db, u, "editar_concepto", "concepto", kid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- documentos del convenio y paritarias

@router.post("/convenios/{cid}/documentos")
async def subir_documento_convenio(cid: int, request: Request, archivo: UploadFile = File(...), tipo: str = Form("ACUERDO"),
                                   titulo: str = Form(...), fecha_firma: date | None = Form(None),
                                   homologacion: str = Form(""), u: Usuario = Depends(requiere("rrhh")),
                                   db: Session = Depends(get_db)):
    contenido = await archivo.read()
    if len(contenido) > 30_000_000:
        raise HTTPException(413, "Archivo demasiado grande")
    carpeta = settings.storage_dir / "convenios" / str(cid)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{secrets.token_hex(8)}_{Path(archivo.filename or 'doc').name}"
    ruta.write_bytes(contenido)
    texto = paritarias.extraer_texto(contenido, archivo.content_type or "")
    doc = DocumentoConvenio(convenio_id=cid, tipo=tipo, titulo=titulo[:200], fecha_firma=fecha_firma,
                            homologacion=homologacion[:120], ruta=str(ruta),
                            sha256=hashlib.sha256(contenido).hexdigest(), texto=texto)
    db.add(doc)
    db.flush()
    act = paritarias.proponer(db, doc) if tipo == "ACUERDO" else None
    auditar(db, u, "subida_documento_convenio", "convenio", cid, despues={"titulo": titulo, "tipo": tipo},
            ip=ip_de(request))
    db.commit()
    return {"documento_id": doc.id, "caracteres_texto": len(texto),
            "actualizacion": None if act is None else {"id": act.id, "metodo": act.metodo, "propuesta": act.propuesta}}


@router.get("/convenios/{cid}/documentos")
def documentos_convenio(cid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [{"id": d.id, "tipo": d.tipo, "titulo": d.titulo, "fecha_firma": d.fecha_firma.isoformat() if d.fecha_firma else None,
             "homologacion": d.homologacion, "subido": d.subido.isoformat()}
            for d in db.scalars(select(DocumentoConvenio).where(DocumentoConvenio.convenio_id == cid)
                                .order_by(DocumentoConvenio.subido.desc()))]


@router.get("/convenios/documentos/{did}/texto")
def texto_documento(did: int, buscar: str = "", u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    d = db.get(DocumentoConvenio, did)
    if not d:
        raise HTTPException(404, "Documento inexistente")
    if buscar:
        lineas = [l for l in d.texto.splitlines() if buscar.lower() in l.lower()]
        return {"titulo": d.titulo, "coincidencias": lineas[:200]}
    return {"titulo": d.titulo, "texto": d.texto}


@router.get("/convenios/{cid}/actualizaciones")
def actualizaciones(cid: int, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    return [{"id": a.id, "documento_id": a.documento_id, "metodo": a.metodo, "estado": a.estado, "propuesta": a.propuesta,
             "resultado": a.resultado} for a in db.scalars(select(ActualizacionConvenio).where(
                 ActualizacionConvenio.convenio_id == cid).order_by(ActualizacionConvenio.id.desc()))]


class AplicarIn(BaseModel):
    propuesta: dict


@router.post("/convenios/actualizaciones/{aid}/aplicar")
def aplicar_actualizacion(aid: int, datos: AplicarIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                          db: Session = Depends(get_db)):
    act = db.get(ActualizacionConvenio, aid)
    if not act or act.estado != "pendiente":
        raise HTTPException(409, "La actualización no está pendiente")
    resultado = paritarias.aplicar(db, act, datos.propuesta, u)
    auditar(db, u, "aplicar_paritaria", "convenio", act.convenio_id, despues=resultado, ip=ip_de(request))
    db.commit()
    return resultado


# ---------------------------------------------------------------- puestos (manual de puestos y carrera)

class PuestoIn(BaseModel):
    nombre: str
    area: str = ""
    nivel: int = 1
    objetivo: str = ""
    tareas: str = ""
    procedimientos: str = ""
    competencias: str = ""
    reporta_a_id: int | None = None
    siguiente_puesto_id: int | None = None
    requisitos_ascenso: str = ""


@router.get("/puestos")
def puestos(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [{"id": p.id, **a_dict(p, list(PuestoIn.model_fields)),
             "ocupantes": db.query(Empleado).filter(Empleado.puesto_id == p.id, Empleado.activo).count()}
            for p in db.scalars(select(Puesto).order_by(Puesto.area, Puesto.nivel))]


@router.post("/puestos")
def crear_puesto(datos: PuestoIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    p = Puesto(**datos.model_dump())
    db.add(p)
    db.flush()
    auditar(db, u, "alta_puesto", "puesto", p.id, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": p.id}


@router.put("/puestos/{pid}")
def editar_puesto(pid: int, datos: PuestoIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                  db: Session = Depends(get_db)):
    p = db.get(Puesto, pid)
    if not p:
        raise HTTPException(404, "Puesto inexistente")
    antes = a_dict(p, list(PuestoIn.model_fields))
    for k, v in datos.model_dump().items():
        setattr(p, k, v)
    auditar(db, u, "editar_puesto", "puesto", pid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- empleados y legajo

class EmpleadoIn(BaseModel):
    legajo: str
    apellido: str
    nombre: str
    cuil: str | None = None
    email: str = ""
    telefono: str = ""
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    fecha_nacimiento: date | None = None
    sucursal_id: int
    puesto_id: int | None = None
    convenio_id: int | None = None
    categoria_id: int | None = None
    sueldo_fuera_convenio: Decimal | None = None
    jefe_id: int | None = None
    cbu: str = ""
    obra_social: str = ""
    obra_social_codigo: str = ""
    horario_entrada: str = "08:00"
    horario_salida: str = "17:00"
    dias_laborables: str = "1,2,3,4,5"
    conyuge: bool = False
    hijos: int = 0
    clarion_usuario_id: int | None = None
    clarion_vendedor_id: int | None = None
    activo: bool = True


def _validar_cuil(cuil: str | None) -> None:
    if not cuil:  # puede quedar vacío (legajo importado del organigrama); sin CUIL no se liquida
        return
    c = "".join(ch for ch in cuil if ch.isdigit())
    if len(c) != 11:
        raise HTTPException(400, "El CUIL debe tener 11 dígitos")
    pesos = [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]
    dv = 11 - sum(int(a) * b for a, b in zip(c[:10], pesos)) % 11
    dv = 0 if dv == 11 else (9 if dv == 10 else dv)
    if dv != int(c[10]):
        raise HTTPException(400, "CUIL inválido (dígito verificador)")


@router.get("/empleados")
def empleados(activos: bool = True, u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")), db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    q = select(Empleado).order_by(Empleado.apellido, Empleado.nombre)
    if activos:
        q = q.where(Empleado.activo)
    return [emp_dict(e) for e in db.scalars(q) if visibles is None or e.id in visibles]


@router.post("/empleados")
def crear_empleado(datos: EmpleadoIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    _validar_cuil(datos.cuil)
    datos.cuil = "".join(ch for ch in datos.cuil if ch.isdigit()) if datos.cuil else None
    e = Empleado(**datos.model_dump())
    db.add(e)
    db.flush()
    auditar(db, u, "alta_empleado", "empleado", e.id, despues=datos.model_dump(exclude={"cbu"}), ip=ip_de(request))
    db.commit()
    return emp_dict(db.get(Empleado, e.id), completo=True)


@router.put("/empleados/{eid}")
def editar_empleado(eid: int, datos: EmpleadoIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                    db: Session = Depends(get_db)):
    e = db.get(Empleado, eid)
    if not e:
        raise HTTPException(404, "Legajo inexistente")
    _validar_cuil(datos.cuil)
    antes = emp_dict(e, completo=True)
    for k, v in datos.model_dump().items():
        setattr(e, k, ("".join(ch for ch in v if ch.isdigit()) or None) if k == "cuil" and v else (None if k == "cuil" else v))
    auditar(db, u, "editar_empleado", "empleado", eid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return emp_dict(e, completo=True)


@router.get("/empleados/{eid}/legajo")
def legajo(eid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Legajo completo: datos, puesto y carrera, vacaciones, novedades, recibos, documentos, evaluaciones,
    dispositivos y el historial de cambios."""
    verificar_acceso_empleado(db, u, eid)
    e = db.get(Empleado, eid)
    if not e:
        raise HTTPException(404, "Legajo inexistente")
    completo = u.rol in ("rrhh", "admin") or u.empleado_id == eid
    from .novedades import nov_dict
    recibos = db.execute(select(Recibo, Liquidacion).join(Liquidacion).where(Recibo.empleado_id == eid)
                         .order_by(Liquidacion.periodo.desc())).all()
    usuarios = list(db.scalars(select(Usuario).where(Usuario.empleado_id == eid)))
    disp = [d for us in usuarios for d in db.scalars(select(Dispositivo).where(Dispositivo.usuario_id == us.id))]
    hist = db.scalars(select(Auditoria).where(Auditoria.entidad == "empleado", Auditoria.entidad_id == str(eid))
                      .order_by(Auditoria.ts.desc()).limit(100)) if u.rol in ("rrhh", "admin", "direccion") else []
    puesto = e.puesto
    siguiente = db.get(Puesto, puesto.siguiente_puesto_id) if puesto and puesto.siguiente_puesto_id else None
    return {
        "empleado": emp_dict(e, completo=completo),
        "puesto": None if not puesto else {"nombre": puesto.nombre, "area": puesto.area, "nivel": puesto.nivel,
                                           "objetivo": puesto.objetivo, "tareas": puesto.tareas,
                                           "procedimientos": puesto.procedimientos, "competencias": puesto.competencias,
                                           "siguiente": siguiente.nombre if siguiente else None,
                                           "requisitos_ascenso": puesto.requisitos_ascenso},
        "vacaciones": [saldo_vacaciones(db, e, a) for a in (date.today().year - 1, date.today().year)],
        "novedades": [nov_dict(n) for n in db.scalars(select(Novedad).where(Novedad.empleado_id == eid)
                                                      .order_by(Novedad.fecha.desc()).limit(200))],
        "recibos": [{"id": r.id, "periodo": l.periodo, "tipo": l.tipo, "estado": l.estado, "neto": str(r.neto),
                     "conformidad": r.conformidad} for r, l in recibos],
        "documentos": [{"id": d.id, "categoria": d.categoria, "titulo": d.titulo, "vence": d.vence.isoformat() if d.vence else None,
                        "subido": d.subido.isoformat()} for d in db.scalars(select(DocumentoLegajo).where(
                            DocumentoLegajo.empleado_id == eid))] if completo else [],
        "evaluaciones": [{"id": v.id, "periodo": v.periodo, "puntajes": v.puntajes, "fortalezas": v.fortalezas,
                          "a_mejorar": v.a_mejorar, "plan_desarrollo": v.plan_desarrollo,
                          "listo_para_ascenso": v.listo_para_ascenso}
                         for v in db.scalars(select(Evaluacion).where(Evaluacion.empleado_id == eid)
                                             .order_by(Evaluacion.periodo.desc()))],
        "dispositivos": [{"id": d.id, "descripcion": d.descripcion, "aprobado": d.aprobado, "creado": d.creado.isoformat()}
                         for d in disp],
        "usuarios": [{"id": us.id, "email": us.email, "rol": us.rol, "activo": us.activo} for us in usuarios],
        "historial": [{"ts": h.ts.isoformat(), "accion": h.accion, "usuario_id": h.usuario_id, "antes": h.antes,
                       "despues": h.despues} for h in hist],
    }


@router.post("/empleados/{eid}/documentos")
async def subir_doc_legajo(eid: int, request: Request, archivo: UploadFile = File(...), categoria: str = Form("OTRO"),
                           titulo: str = Form(...), vence: date | None = Form(None),
                           u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    contenido = await archivo.read()
    if len(contenido) > 15_000_000:
        raise HTTPException(413, "Archivo demasiado grande")
    carpeta = settings.storage_dir / "legajos" / str(eid)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{secrets.token_hex(12)}.bin"
    ruta.write_bytes(cifrar(contenido))
    d = DocumentoLegajo(empleado_id=eid, categoria=categoria[:40], titulo=titulo[:200],
                        nombre_archivo=(archivo.filename or "doc")[:200], mime=archivo.content_type or "application/octet-stream",
                        ruta=str(ruta), sha256=hashlib.sha256(contenido).hexdigest(), vence=vence)
    db.add(d)
    db.flush()
    auditar(db, u, "alta_documento_legajo", "empleado", eid, despues={"titulo": titulo}, ip=ip_de(request))
    db.commit()
    return {"id": d.id}


@router.get("/empleados/documentos/{did}")
def bajar_doc_legajo(did: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    d = db.get(DocumentoLegajo, did)
    if not d or (u.rol not in ("rrhh", "admin") and u.empleado_id != d.empleado_id):
        raise HTTPException(404, "Documento inexistente")
    auditar(db, u, "lectura_documento_legajo", "empleado", d.empleado_id, ip=ip_de(request))
    db.commit()
    return Response(descifrar(Path(d.ruta).read_bytes()), media_type=d.mime,
                    headers={"Content-Disposition": f'inline; filename="{d.nombre_archivo}"'})


class EgresoIn(BaseModel):
    fecha_egreso: date
    motivo: str = "despido_sin_causa"
    preaviso_otorgado: bool = False
    registrar: bool = False


@router.post("/empleados/{eid}/egreso")
def egreso(eid: int, datos: EgresoIn, request: Request, u: Usuario = Depends(requiere("rrhh", "direccion")),
           db: Session = Depends(get_db)):
    """Con la fecha de egreso calcula indemnización, preaviso, integración, vacaciones y SAC proporcionales."""
    e = db.get(Empleado, eid)
    if not e:
        raise HTTPException(404, "Legajo inexistente")
    if datos.motivo not in ("despido_sin_causa", "renuncia"):
        raise HTTPException(400, "Motivo inválido")
    res = calcular_egreso(db, e, datos.fecha_egreso, datos.motivo, datos.preaviso_otorgado)
    if datos.registrar:
        if u.rol not in ("rrhh", "admin"):
            raise HTTPException(403, "Sólo RRHH registra el egreso")
        antes = {"fecha_egreso": e.fecha_egreso, "activo": e.activo}
        e.fecha_egreso, e.activo = datos.fecha_egreso, False
        auditar(db, u, "registrar_egreso", "empleado", eid, antes, {**datos.model_dump(), "calculo": res}, ip_de(request))
        db.commit()
    return res


class UsuarioIn(BaseModel):
    email: str  # email o nombre de usuario (con eso se ingresa)
    rol: str = "empleado"
    empleado_id: int | None = None
    sucursal_kiosco_id: int | None = None
    nombre: str = ""
    vence: date | None = None


@router.post("/usuarios")
def crear_usuario(datos: UsuarioIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    if datos.rol in ("admin", "direccion") and u.rol != "admin":
        raise HTTPException(403, "Sólo un administrador crea usuarios de Dirección o administración")
    clave = secrets.token_urlsafe(9) + "A1"
    if datos.rol not in ROLES:
        raise HTTPException(400, "Rol inexistente")
    if not datos.email.strip():
        raise HTTPException(400, "Falta el usuario o email")
    if db.scalars(select(Usuario).where(Usuario.email == datos.email.strip().lower())).first():
        raise HTTPException(409, "Ya existe un usuario con ese nombre o email")
    nuevo = Usuario(email=datos.email.strip().lower(), rol=datos.rol, empleado_id=datos.empleado_id,
                    sucursal_kiosco_id=datos.sucursal_kiosco_id, password_hash=hash_password(clave),
                    nombre=datos.nombre.strip(), vence=datos.vence)
    db.add(nuevo)
    db.flush()
    auditar(db, u, "alta_usuario", "usuario", nuevo.id, despues={"email": nuevo.email, "rol": nuevo.rol}, ip=ip_de(request))
    db.commit()
    return {"id": nuevo.id, "clave_inicial": clave, "aviso": "Entregar la clave en forma personal; se cambia al ingresar."}


def _usuario_dict(us: Usuario) -> dict:
    return {"id": us.id, "usuario": us.email, "nombre": us.nombre or (us.empleado.nombre_completo if us.empleado else ""),
            "rol": us.rol, "activo": us.activo, "vence": us.vence.isoformat() if us.vence else None,
            "empleado_id": us.empleado_id, "legajo": us.empleado.legajo if us.empleado else "",
            "debe_cambiar_clave": us.debe_cambiar_clave, "totp_activo": us.totp_activo,
            "bloqueado": bool(us.bloqueado_hasta), "sucursales_gerencia": us.sucursales_gerencia or []}


@router.get("/usuarios")
def listar_usuarios(u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    return [_usuario_dict(x) for x in db.scalars(select(Usuario).order_by(Usuario.rol, Usuario.email))]


class UsuarioCambio(BaseModel):
    rol: str | None = None
    activo: bool | None = None
    vence: date | None = None
    quitar_vencimiento: bool = False
    nombre: str | None = None
    sucursales_gerencia: list[int] | None = None


@router.put("/usuarios/{uid}")
def cambiar_usuario(uid: int, datos: UsuarioCambio, request: Request, u: Usuario = Depends(requiere("rrhh")),
                    db: Session = Depends(get_db)):
    us = db.get(Usuario, uid)
    if not us:
        raise HTTPException(404, "Usuario inexistente")
    if (us.rol in ("admin", "direccion") or datos.rol in ("admin", "direccion")) and u.rol != "admin":
        raise HTTPException(403, "Sólo un administrador cambia usuarios de Dirección o administración")
    if datos.rol is not None and datos.rol not in ROLES:
        raise HTTPException(400, "Rol inexistente")
    antes = _usuario_dict(us)
    if datos.rol is not None:
        us.rol = datos.rol
    if datos.activo is not None:
        if us.id == u.id and not datos.activo:
            raise HTTPException(400, "No puede desactivar su propio usuario")
        us.activo = datos.activo
    if datos.vence is not None:
        us.vence = datos.vence
    if datos.quitar_vencimiento:
        us.vence = None
    if datos.nombre is not None:
        us.nombre = datos.nombre.strip()
    if datos.sucursales_gerencia is not None:
        us.sucursales_gerencia = datos.sucursales_gerencia
    auditar(db, u, "cambiar_usuario", "usuario", uid, antes, _usuario_dict(us), ip=ip_de(request))
    db.commit()
    return _usuario_dict(us)


@router.post("/usuarios/{uid}/blanquear")
def blanquear_clave(uid: int, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    """Clave provisoria nueva (se cambia al ingresar), desbloquea y, si se pide, quita el segundo factor."""
    us = db.get(Usuario, uid)
    if not us:
        raise HTTPException(404, "Usuario inexistente")
    if us.rol in ("admin", "direccion") and u.rol != "admin":
        raise HTTPException(403, "Sólo un administrador blanquea usuarios de Dirección o administración")
    clave = secrets.token_urlsafe(9) + "A1"
    us.password_hash, us.debe_cambiar_clave = hash_password(clave), True
    us.intentos_fallidos, us.bloqueado_hasta = 0, None
    us.totp_activo, us.totp_secret = False, None
    auditar(db, u, "blanquear_clave", "usuario", uid, ip=ip_de(request))
    db.commit()
    return {"clave_inicial": clave, "aviso": "Entregar la clave en forma personal; se cambia al ingresar. El segundo factor se vuelve a configurar."}


@router.post("/dispositivos/{did}/aprobar")
def aprobar_dispositivo(did: int, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    d = db.get(Dispositivo, did)
    if not d:
        raise HTTPException(404, "Dispositivo inexistente")
    d.aprobado = True
    auditar(db, u, "aprobar_dispositivo", "dispositivo", did, ip=ip_de(request))
    db.commit()
    return {"ok": True}


@router.get("/dispositivos/pendientes")
def dispositivos_pendientes(u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    out = []
    for d in db.scalars(select(Dispositivo).where(Dispositivo.aprobado.is_(False))):
        us = db.get(Usuario, d.usuario_id)
        out.append({"id": d.id, "usuario": us.email, "empleado": us.empleado.nombre_completo if us.empleado else "",
                    "descripcion": d.descripcion, "creado": d.creado.isoformat()})
    return out


class EvaluacionIn(BaseModel):
    periodo: str
    puntajes: dict
    fortalezas: str = ""
    a_mejorar: str = ""
    plan_desarrollo: str = ""
    listo_para_ascenso: bool = False


@router.post("/empleados/{eid}/evaluaciones")
def evaluar(eid: int, datos: EvaluacionIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
            db: Session = Depends(get_db)):
    verificar_acceso_empleado(db, u, eid)
    if eid == u.empleado_id:
        raise HTTPException(409, "No puede evaluarse a sí mismo")
    v = Evaluacion(empleado_id=eid, evaluador_id=u.id, **datos.model_dump())
    db.add(v)
    db.flush()
    auditar(db, u, "evaluacion", "empleado", eid, despues=datos.model_dump(), ip=ip_de(request))
    db.commit()
    return {"id": v.id}


# ---------------------------------------------------------------- parámetros, feriados, auditoría

@router.get("/parametros")
def parametros(u: Usuario = Depends(requiere("rrhh", "direccion")), db: Session = Depends(get_db)):
    for k in DEFAULTS:
        get_param(db, k)
    db.commit()
    return [{"clave": p.clave, "valor": p.valor, "descripcion": p.descripcion,
             "actualizado": p.actualizado.isoformat() if p.actualizado else None}
            for p in db.scalars(select(Parametro).order_by(Parametro.clave))]


class ParamIn(BaseModel):
    valor: dict | list


@router.put("/parametros/{clave}")
def guardar_parametro(clave: str, datos: ParamIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                      db: Session = Depends(get_db)):
    if clave not in DEFAULTS:
        raise HTTPException(404, "Parámetro inexistente")
    if clave == "presupuesto_personal":   # tiene su circuito: propuesta de RRHH y aprobación de la Dirección
        raise HTTPException(409, "El presupuesto de personal se edita en «Presupuesto de personal», donde lo aprueba la Dirección.")
    try:
        validar_vigencias(datos.valor)
    except ValueError as ex:
        raise HTTPException(400, f"Vigencias: {ex}")
    p = db.get(Parametro, clave)
    antes = p.valor if p else None
    if p is None:
        p = Parametro(clave=clave, valor=datos.valor, descripcion=DEFAULTS[clave][1])
        db.add(p)
    p.valor, p.actualizado = datos.valor, datetime.now(timezone.utc)
    auditar(db, u, "editar_parametro", "parametro", clave, {"valor": antes}, {"valor": datos.valor}, ip_de(request))
    db.commit()
    return {"ok": True}


@router.get("/feriados")
def feriados(anio: int, sucursal_id: int | None = None, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    s = db.get(Sucursal, sucursal_id) if sucursal_id else None
    cal = calendario(anio, get_param(db, "feriados_ajustes"), s.provincia if s else "", sucursal_id, "")
    return [{"fecha": f.isoformat(), **d} for f, d in cal.items()]


@router.get("/auditoria")
def auditoria(entidad: str | None = None, limite: int = 200, u: Usuario = Depends(requiere("rrhh", "direccion")),
              db: Session = Depends(get_db)):
    q = select(Auditoria).order_by(Auditoria.id.desc()).limit(min(limite, 2000))
    if entidad:
        q = q.where(Auditoria.entidad == entidad)
    ok, roto = verificar_cadena_auditoria(db)
    return {"integridad_ok": ok, "primer_registro_alterado": roto,
            "registros": [{"id": a.id, "ts": a.ts.isoformat(), "usuario_id": a.usuario_id, "accion": a.accion,
                           "entidad": a.entidad, "entidad_id": a.entidad_id, "ip": a.ip} for a in db.scalars(q)]}




# ---------------------------------------------------------------- requisitos de ingreso y procedimientos

@router.get("/empleados/{eid}/requisitos")
def requisitos(eid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Lista de documentos exigidos al ingresar y cuáles ya están escaneados en el legajo."""
    verificar_acceso_empleado(db, u, eid)
    cargados = {d.categoria for d in db.scalars(select(DocumentoLegajo).where(DocumentoLegajo.empleado_id == eid))}
    filas = [{**r, "presentado": r["codigo"] in cargados} for r in get_param(db, "requisitos_ingreso")]
    faltan = [r["titulo"] for r in filas if r["obligatorio"] and not r["presentado"]]
    return {"requisitos": filas, "completo": not faltan, "faltan": faltan}


@router.get("/procedimientos")
def procedimientos(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return get_param(db, "procedimientos")


@router.get("/procedimientos/{clave}/{ref_id}")
def checklist(clave: str, ref_id: int, u: Usuario = Depends(requiere("gerente", "rrhh", "contable", "direccion")),
              db: Session = Depends(get_db)):
    from ..models import PasoControl
    proc = get_param(db, "procedimientos").get(clave)
    if not proc:
        raise HTTPException(404, "Procedimiento inexistente")
    hechos = {p.paso: p for p in db.scalars(select(PasoControl).where(PasoControl.procedimiento == clave,
                                                                      PasoControl.ref_id == ref_id))}
    pasos = []
    for i, p in enumerate(proc["pasos"]):
        h = hechos.get(i)
        pasos.append({**p, "indice": i, "hecho": bool(h and h.hecho), "nota": h.nota if h else "",
                      "por": db.get(Usuario, h.usuario_id).email if h and h.usuario_id else None,
                      "ts": h.ts.isoformat() if h else None})
    return {"titulo": proc["titulo"], "pasos": pasos, "avance_pct": round(100 * sum(p["hecho"] for p in pasos) / len(pasos))}


class PasoIn(BaseModel):
    hecho: bool = True
    nota: str = ""


@router.post("/procedimientos/{clave}/{ref_id}/{paso}")
def marcar_paso(clave: str, ref_id: int, paso: int, datos: PasoIn, request: Request,
                u: Usuario = Depends(requiere("gerente", "rrhh", "contable", "direccion")), db: Session = Depends(get_db)):
    from ..models import PasoControl
    p = db.scalars(select(PasoControl).where(PasoControl.procedimiento == clave, PasoControl.ref_id == ref_id,
                                             PasoControl.paso == paso)).first()
    if p is None:
        p = PasoControl(procedimiento=clave, ref_id=ref_id, paso=paso)
        db.add(p)
    p.hecho, p.nota, p.usuario_id, p.ts = datos.hecho, datos.nota[:300], u.id, datetime.now(timezone.utc)
    auditar(db, u, "paso_procedimiento", clave, ref_id, despues={"paso": paso, **datos.model_dump()}, ip=ip_de(request))
    db.commit()
    return {"ok": True}
