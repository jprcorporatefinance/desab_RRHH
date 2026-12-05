import base64
import hashlib
import random
import secrets
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..asistencia import (TZ, codigo_qr, distancia_m, ip_en_red_de, procesar_dia, qr_valido, registrar_conectados,
                          sucursal_mas_cercana)
from ..config import settings
from ..db import get_db
from ..models import AgenteRed, Dispositivo, Empleado, Fichada, IdentificadorRed, JornadaDia, Sucursal, Usuario
from ..params import get_param
from ..security import (auditar, cifrar, empleado_de, ids_a_cargo, ip_de, limitar, requiere, usuario_actual,
                        verificar_acceso_empleado)

router = APIRouter(prefix="/api/asistencia", tags=["asistencia"])


def _fichada_dict(f: Fichada) -> dict:
    return {"id": f.id, "empleado_id": f.empleado_id, "empleado": f.empleado.nombre_completo, "tipo": f.tipo,
            "ts": f.ts.isoformat(), "lat": f.lat, "lon": f.lon, "precision_m": f.precision_m,
            "sucursal_id": f.sucursal_id, "distancia_m": round(f.distancia_m) if f.distancia_m is not None else None,
            "dentro_geocerca": f.dentro_geocerca, "qr_ok": f.qr_ok, "dispositivo_ok": f.dispositivo_ok,
            "red_ok": f.red_ok, "con_selfie": bool(f.selfie_ruta), "metodo": f.metodo, "estado": f.estado,
            "observacion": f.observacion}


@router.get("/estado")
def estado(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Qué le toca fichar ahora a la persona y si esta vez se le pide selfie."""
    emp = empleado_de(u)
    hoy_ini = datetime.combine(datetime.now(TZ).date(), datetime.min.time(), TZ).astimezone(timezone.utc)
    ultima = db.scalars(select(Fichada).where(Fichada.empleado_id == emp.id, Fichada.ts >= hoy_ini,
                                              Fichada.estado != "anulada").order_by(Fichada.ts.desc())).first()
    reglas = get_param(db, "asistencia")
    return {"proxima": "S" if ultima and ultima.tipo == "E" else "E",
            "ultima": _fichada_dict(ultima) if ultima else None,
            "requiere_qr": bool(reglas.get("requiere_qr", True)),
            "pedir_selfie": random.random() * 100 < float(reglas.get("selfie_aleatoria_pct", 0)),
            "sucursal": {"id": emp.sucursal.id, "nombre": emp.sucursal.nombre, "lat": emp.sucursal.lat,
                         "lon": emp.sucursal.lon, "radio_m": emp.sucursal.radio_m}}


class FicharIn(BaseModel):
    tipo: str | None = None
    lat: float | None = None
    lon: float | None = None
    precision_m: float | None = None
    sucursal_qr: int | None = None
    codigo_qr: str | None = None
    device_id: str | None = None
    selfie_b64: str | None = None


@router.post("/fichar")
def fichar(datos: FicharIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    emp = empleado_de(u)
    limitar(f"fichar:{emp.id}", maximo=6, ventana_s=60)
    reglas = get_param(db, "asistencia")
    ip = ip_de(request)
    tipo = datos.tipo or estado(u, db)["proxima"]
    if tipo not in ("E", "S"):
        raise HTTPException(400, "Tipo de fichada inválido")

    suc, dist = (None, None)
    if datos.lat is not None and datos.lon is not None:
        suc, dist = sucursal_mas_cercana(db, datos.lat, datos.lon)
    if datos.sucursal_qr:
        s_qr = db.get(Sucursal, datos.sucursal_qr)
        if s_qr and datos.lat is not None and s_qr.lat is not None:
            suc, dist = s_qr, distancia_m(datos.lat, datos.lon, s_qr.lat, s_qr.lon)
        elif s_qr:
            suc = s_qr
    dentro = bool(suc and dist is not None and dist <= suc.radio_m and
                  (datos.precision_m or 0) <= float(reglas.get("precision_max_m", 150)))
    qr_ok = bool(suc and qr_valido(suc, datos.codigo_qr))
    disp = db.scalars(select(Dispositivo).where(Dispositivo.usuario_id == u.id,
                                                Dispositivo.device_id == (datos.device_id or ""))).first()
    disp_ok = bool(disp and disp.aprobado)
    red_ok = ip_en_red_de(db, ip, suc.id if suc else None)

    motivos = []
    if not dentro:
        motivos.append("fuera de la geocerca o sin GPS preciso")
    if reglas.get("requiere_qr", True) and not qr_ok:
        motivos.append("sin QR válido de la sucursal")
    if not disp_ok:
        motivos.append("celular no aprobado")
    f = Fichada(empleado_id=emp.id, tipo=tipo, lat=datos.lat, lon=datos.lon, precision_m=datos.precision_m,
                sucursal_id=suc.id if suc else None, distancia_m=dist, dentro_geocerca=dentro, qr_ok=qr_ok,
                dispositivo_ok=disp_ok, red_ok=red_ok, metodo="qr" if qr_ok else "app", ip=ip,
                estado="ok" if not motivos else "revisar", observacion="; ".join(motivos)[:200])
    if datos.selfie_b64:
        crudo = base64.b64decode(datos.selfie_b64.split(",")[-1])[:3_000_000]
        carpeta = settings.storage_dir / "selfies" / str(emp.id)
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{secrets.token_hex(4)}.bin"
        ruta.write_bytes(cifrar(crudo))
        f.selfie_ruta = str(ruta)
    db.add(f)
    db.flush()
    auditar(db, u, "fichada", "fichada", f.id, despues={"tipo": tipo, "estado": f.estado}, ip=ip)
    db.commit()
    db.refresh(f)
    return _fichada_dict(f)


@router.get("/mis-fichadas")
def mis_fichadas(dias: int = 14, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    emp = empleado_de(u)
    desde = datetime.now(timezone.utc) - timedelta(days=min(dias, 92))
    return [_fichada_dict(f) for f in db.scalars(select(Fichada).where(
        Fichada.empleado_id == emp.id, Fichada.ts >= desde).order_by(Fichada.ts.desc()))]


@router.get("/fichadas")
def fichadas(desde: date, hasta: date, empleado_id: int | None = None, solo_revisar: bool = False,
             u: Usuario = Depends(requiere("jefe", "rrhh", "direccion")), db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    q = select(Fichada).where(Fichada.ts >= datetime.combine(desde, datetime.min.time(), TZ),
                              Fichada.ts < datetime.combine(hasta + timedelta(days=1), datetime.min.time(), TZ))
    if empleado_id:
        q = q.where(Fichada.empleado_id == empleado_id)
    if solo_revisar:
        q = q.where(Fichada.estado == "revisar")
    return [_fichada_dict(f) for f in db.scalars(q.order_by(Fichada.ts.desc()).limit(2000))
            if visibles is None or f.empleado_id in visibles]


class RevisionIn(BaseModel):
    estado: str  # ok / anulada
    observacion: str = ""


@router.post("/fichadas/{fid}/revisar")
def revisar_fichada(fid: int, datos: RevisionIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
                    db: Session = Depends(get_db)):
    f = db.get(Fichada, fid)
    if not f:
        raise HTTPException(404, "Fichada inexistente")
    verificar_acceso_empleado(db, u, f.empleado_id)
    if datos.estado not in ("ok", "anulada"):
        raise HTTPException(400, "Estado inválido")
    antes = {"estado": f.estado}
    f.estado = datos.estado
    f.observacion = (f.observacion + f" | Revisada: {datos.observacion}")[:200]
    auditar(db, u, "revision_fichada", "fichada", f.id, antes, {"estado": f.estado}, ip_de(request))
    db.commit()
    return _fichada_dict(f)


class ManualIn(BaseModel):
    empleado_id: int
    tipo: str
    fecha_hora: datetime
    motivo: str


@router.post("/fichada-manual")
def fichada_manual(datos: ManualIn, request: Request, u: Usuario = Depends(requiere("jefe", "rrhh")),
                   db: Session = Depends(get_db)):
    verificar_acceso_empleado(db, u, datos.empleado_id)
    if len(datos.motivo.strip()) < 5:
        raise HTTPException(400, "Indique el motivo de la fichada manual")
    ts = datos.fecha_hora if datos.fecha_hora.tzinfo else datos.fecha_hora.replace(tzinfo=TZ)
    f = Fichada(empleado_id=datos.empleado_id, tipo=datos.tipo, ts=ts.astimezone(timezone.utc), metodo="manual",
                estado="ok", observacion=f"Manual por {u.email}: {datos.motivo}"[:200], ip=ip_de(request))
    db.add(f)
    db.flush()
    auditar(db, u, "fichada_manual", "fichada", f.id, despues={"empleado": datos.empleado_id, "motivo": datos.motivo},
            ip=ip_de(request))
    db.commit()
    return _fichada_dict(f)


# ---------------------------------------------------------------- QR del kiosco

@router.get("/qr/{sucursal_id}")
def qr(sucursal_id: int, u: Usuario = Depends(requiere("kiosco", "rrhh")), db: Session = Depends(get_db)):
    if u.rol == "kiosco" and u.sucursal_kiosco_id != sucursal_id:
        raise HTTPException(403, "Este kiosco pertenece a otra sucursal")
    s = db.get(Sucursal, sucursal_id)
    if not s:
        raise HTTPException(404, "Sucursal inexistente")
    codigo = codigo_qr(s)
    vence = 30 - int(datetime.now(timezone.utc).timestamp()) % 30
    return {"sucursal": s.nombre, "codigo": codigo, "vence_en_s": vence,
            "url": f"{settings.public_base_url.rstrip('/')}/fichar?s={s.id}&c={codigo}"}


# ---------------------------------------------------------------- agente de red

class ConectadosIn(BaseModel):
    identificadores: list[str]
    momento: datetime | None = None


@router.post("/red/conectados")
def red_conectados(datos: ConectadosIn, x_agente_token: str = Header(...), db: Session = Depends(get_db)):
    ag = db.scalars(select(AgenteRed).where(
        AgenteRed.token_hash == hashlib.sha256(x_agente_token.encode()).hexdigest(), AgenteRed.activo)).first()
    if not ag:
        raise HTTPException(401, "Agente no autorizado")
    limitar(f"agente:{ag.id}", maximo=30)
    momento = datos.momento or datetime.now(timezone.utc)
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    r = registrar_conectados(db, ag, datos.identificadores[:2000], momento)
    db.commit()
    return r


class AgenteIn(BaseModel):
    sucursal_id: int
    nombre: str
    redes_ip: str = ""


@router.post("/red/agentes")
def crear_agente(datos: AgenteIn, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    token = secrets.token_urlsafe(32)
    ag = AgenteRed(sucursal_id=datos.sucursal_id, nombre=datos.nombre, redes_ip=datos.redes_ip,
                   token_hash=hashlib.sha256(token.encode()).hexdigest())
    db.add(ag)
    db.flush()
    auditar(db, u, "alta_agente_red", "agente_red", ag.id, despues={"sucursal": datos.sucursal_id}, ip=ip_de(request))
    db.commit()
    return {"id": ag.id, "token": token, "aviso": "Guarde el token: no se vuelve a mostrar."}


@router.get("/red/agentes")
def agentes(u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    return [{"id": a.id, "sucursal_id": a.sucursal_id, "nombre": a.nombre, "redes_ip": a.redes_ip, "activo": a.activo,
             "ultimo_contacto": a.ultimo_contacto.isoformat() if a.ultimo_contacto else None}
            for a in db.scalars(select(AgenteRed))]


class IdentificadorIn(BaseModel):
    empleado_id: int
    tipo: str  # radius / mac
    valor: str


@router.post("/red/identificadores")
def alta_identificador(datos: IdentificadorIn, request: Request, u: Usuario = Depends(requiere("rrhh")),
                       db: Session = Depends(get_db)):
    if datos.tipo not in ("radius", "mac"):
        raise HTTPException(400, "Tipo inválido")
    i = IdentificadorRed(empleado_id=datos.empleado_id, tipo=datos.tipo, valor=datos.valor.strip().lower())
    db.add(i)
    auditar(db, u, "alta_identificador_red", "empleado", datos.empleado_id, despues={"tipo": datos.tipo},
            ip=ip_de(request))
    db.commit()
    return {"id": i.id}


# ---------------------------------------------------------------- jornadas

@router.post("/procesar")
def procesar(fecha: date, request: Request, u: Usuario = Depends(requiere("rrhh")), db: Session = Depends(get_db)):
    r = procesar_dia(db, fecha)
    auditar(db, u, "procesar_asistencia", "jornada", fecha.isoformat(), despues=r, ip=ip_de(request))
    db.commit()
    return r


@router.get("/jornadas")
def jornadas(desde: date, hasta: date, empleado_id: int | None = None, u: Usuario = Depends(usuario_actual),
             db: Session = Depends(get_db)):
    visibles = ids_a_cargo(db, u)
    q = select(JornadaDia).where(JornadaDia.fecha >= desde, JornadaDia.fecha <= hasta)
    if empleado_id:
        q = q.where(JornadaDia.empleado_id == empleado_id)
    out = []
    for j in db.scalars(q.order_by(JornadaDia.fecha.desc())):
        if visibles is not None and j.empleado_id not in visibles:
            continue
        e = db.get(Empleado, j.empleado_id)
        out.append({"fecha": j.fecha.isoformat(), "empleado_id": j.empleado_id, "empleado": e.nombre_completo,
                    "sucursal": e.sucursal.nombre,
                    "entrada": j.entrada.astimezone(TZ).strftime("%H:%M") if j.entrada else None,
                    "salida": j.salida.astimezone(TZ).strftime("%H:%M") if j.salida else None,
                    "horas": round(j.minutos_trabajados / 60, 2), "horas_red": round(j.minutos_red / 60, 2),
                    "teoricas": round(j.minutos_teoricos / 60, 2), "tardanza_min": j.tardanza_min,
                    "extra_min": j.extra_min, "estado": j.estado, "fuente": j.fuente, "observacion": j.observacion})
    return out
