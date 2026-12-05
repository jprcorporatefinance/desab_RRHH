import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import FragmentoAudio, Reunion, Usuario
from ..reuniones import (_nombre, armar_transcripcion, destinatarios, enviar, generar_minuta, html_minuta,
                         transcribir_fragmento)
from ..security import auditar, cifrar, ip_de, usuario_actual

router = APIRouter(prefix="/api/reuniones", tags=["reuniones"])


def _puede_ver(u: Usuario, r: Reunion) -> bool:
    return u.rol in ("direccion", "admin") or u.id == r.organizador_id or u.id in (r.participantes or [])


def _reu(db, rid, u) -> Reunion:
    r = db.get(Reunion, rid)
    if not r or not _puede_ver(u, r):
        raise HTTPException(404, "Reunión inexistente")
    return r


def reu_dict(db: Session, r: Reunion, completo: bool = False) -> dict:
    d = {"id": r.id, "titulo": r.titulo, "objetivo": r.objetivo, "agenda": r.agenda, "fecha_hora": r.fecha_hora.isoformat(),
         "duracion_estimada_min": r.duracion_estimada_min, "modalidad": r.modalidad, "lugar": r.lugar,
         "sala_virtual": r.sala_virtual, "organizador": _nombre(db, r.organizador_id), "organizador_id": r.organizador_id,
         "participantes": [{"id": p, "nombre": _nombre(db, p)} for p in r.participantes or []],
         "destinatarios_extra": r.destinatarios_extra, "estado": r.estado, "documentos_previos": r.documentos_previos,
         "inicio_real": r.inicio_real.isoformat() if r.inicio_real else None,
         "fin_real": r.fin_real.isoformat() if r.fin_real else None, "asistentes": r.asistentes,
         "enviada_ts": r.enviada_ts.isoformat() if r.enviada_ts else None, "juicio": r.juicio}
    if completo:
        d.update({"transcripcion": r.transcripcion, "minuta": r.minuta, "enviada_a": r.enviada_a,
                  "tramos": [{"id": f.id, "hablante": _nombre(db, f.usuario_id), "estado": f.estado, "error": f.error,
                              "duracion_s": f.duracion_s} for f in db.scalars(
                      select(FragmentoAudio).where(FragmentoAudio.reunion_id == r.id).order_by(FragmentoAudio.inicio))]})
    return d


class ReunionIn(BaseModel):
    titulo: str
    objetivo: str
    agenda: list[dict] = []
    fecha_hora: datetime
    duracion_estimada_min: int = 60
    modalidad: str = "virtual"
    lugar: str = ""
    participantes: list[int] = []
    destinatarios_extra: list[str] = []
    documentos_previos: str = ""
    reunion_anterior_id: int | None = None


@router.post("")
def crear(datos: ReunionIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    if len(datos.objetivo.strip()) < 10:
        raise HTTPException(400, "Defina el objetivo de la reunión: es contra lo que se la evalúa")
    r = Reunion(organizador_id=u.id, sala_virtual=f"desab-{secrets.token_urlsafe(8)}", **datos.model_dump())
    if u.id not in r.participantes:
        r.participantes = [u.id, *r.participantes]
    db.add(r)
    db.flush()
    auditar(db, u, "alta_reunion", "reunion", r.id, despues={"titulo": r.titulo}, ip=ip_de(request))
    db.commit()
    return reu_dict(db, r)


@router.get("")
def listar(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [reu_dict(db, r) for r in db.scalars(select(Reunion).order_by(Reunion.fecha_hora.desc()).limit(300))
            if _puede_ver(u, r)]


@router.get("/participantes")
def candidatos(u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    return [{"id": x.id, "nombre": _nombre(db, x.id), "email": x.email, "rol": x.rol}
            for x in db.scalars(select(Usuario).where(Usuario.activo, Usuario.rol != "kiosco"))]


@router.get("/{rid}")
def ver(rid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    r = _reu(db, rid, u)
    return {**reu_dict(db, r, completo=True), "destinatarios": destinatarios(db, r)}


class IngresoIn(BaseModel):
    consentimiento: bool


@router.post("/{rid}/ingresar")
def ingresar(rid: int, datos: IngresoIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Cada persona entra con su usuario y acepta la grabación (queda registrado)."""
    r = _reu(db, rid, u)
    if not datos.consentimiento:
        raise HTTPException(400, "Para participar hay que aceptar la grabación y transcripción de la reunión")
    ahora = datetime.now(timezone.utc)
    if r.estado == "programada":
        r.estado, r.inicio_real = "en_curso", ahora
    asist = [a for a in (r.asistentes or []) if a["usuario_id"] != u.id]
    previo = next((a for a in (r.asistentes or []) if a["usuario_id"] == u.id), None)
    asist.append({"usuario_id": u.id, "nombre": _nombre(db, u.id), "ingreso": (previo or {}).get("ingreso", ahora.isoformat()),
                  "egreso": None, "consentimiento": ahora.isoformat()})
    r.asistentes = asist
    auditar(db, u, "ingreso_reunion", "reunion", rid, despues={"consentimiento": True}, ip=ip_de(request))
    db.commit()
    return {"sala_virtual": r.sala_virtual, "estado": r.estado, "inicio_real": r.inicio_real.isoformat()}


@router.post("/{rid}/audio")
async def subir_audio(rid: int, request: Request, archivo: UploadFile = File(...), inicio: datetime = Form(...),
                      duracion_s: float = Form(0), sala: bool = Form(False), u: Usuario = Depends(usuario_actual),
                      db: Session = Depends(get_db)):
    """Tramo de audio del micrófono de la persona (atribución por usuario) o de la sala (grabación grupal)."""
    r = _reu(db, rid, u)
    if r.estado not in ("en_curso", "finalizada"):
        raise HTTPException(409, "La reunión no está en curso")
    contenido = await archivo.read()
    if len(contenido) > 60_000_000:
        raise HTTPException(413, "Tramo demasiado grande: subir en partes")
    carpeta = settings.storage_dir / "reuniones" / str(rid)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{secrets.token_hex(10)}.bin"
    ruta.write_bytes(cifrar(contenido))
    f = FragmentoAudio(reunion_id=rid, usuario_id=None if sala else u.id, inicio=inicio, duracion_s=duracion_s,
                       ruta=str(ruta), mime=(archivo.content_type or "audio/webm")[:60])
    db.add(f)
    db.commit()
    return {"id": f.id}


@router.post("/{rid}/finalizar")
def finalizar(rid: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    r = _reu(db, rid, u)
    if u.id != r.organizador_id and u.rol not in ("direccion", "admin"):
        raise HTTPException(403, "Finaliza el organizador")
    ahora = datetime.now(timezone.utc)
    r.estado, r.fin_real = "finalizada", ahora
    r.asistentes = [{**a, "egreso": a.get("egreso") or ahora.isoformat()} for a in r.asistentes or []]
    auditar(db, u, "fin_reunion", "reunion", rid, ip=ip_de(request))
    db.commit()
    return reu_dict(db, r)


class ProcesarIn(BaseModel):
    voces: dict = {}  # para grabación de sala: {"SPEAKER_00": usuario_id}


@router.post("/{rid}/procesar")
def procesar(rid: int, datos: ProcesarIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    """Transcribe lo pendiente, arma la transcripción con nombres, la minuta y el juicio sobre el objetivo."""
    r = _reu(db, rid, u)
    if r.estado not in ("finalizada", "procesada"):
        raise HTTPException(409, "Primero finalice la reunión")
    for f in db.scalars(select(FragmentoAudio).where(FragmentoAudio.reunion_id == rid,
                                                     FragmentoAudio.estado.in_(["pendiente", "error"]))):
        transcribir_fragmento(db, f)
    r.transcripcion = armar_transcripcion(db, r, datos.voces)
    generar_minuta(db, r)
    r.estado = "procesada"
    auditar(db, u, "procesar_reunion", "reunion", rid, despues={"frases": len(r.transcripcion)}, ip=ip_de(request))
    db.commit()
    return reu_dict(db, r, completo=True)


class MinutaIn(BaseModel):
    minuta: dict
    juicio: dict


@router.put("/{rid}/minuta")
def editar_minuta(rid: int, datos: MinutaIn, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    r = _reu(db, rid, u)
    if u.id != r.organizador_id and u.rol not in ("direccion", "admin"):
        raise HTTPException(403, "Edita el organizador o la Dirección")
    antes = {"minuta": r.minuta, "juicio": r.juicio}
    r.minuta, r.juicio = datos.minuta, datos.juicio
    auditar(db, u, "editar_minuta", "reunion", rid, antes, datos.model_dump(), ip_de(request))
    db.commit()
    return {"ok": True}


@router.post("/{rid}/enviar")
def enviar_minuta(rid: int, request: Request, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    r = _reu(db, rid, u)
    try:
        para = enviar(db, r)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    r.enviada_ts, r.enviada_a = datetime.now(timezone.utc), para
    auditar(db, u, "enviar_minuta", "reunion", rid, despues={"para": para}, ip=ip_de(request))
    db.commit()
    return {"enviada_a": para}


@router.get("/{rid}/minuta.html")
def minuta_html(rid: int, u: Usuario = Depends(usuario_actual), db: Session = Depends(get_db)):
    from fastapi.responses import HTMLResponse
    return HTMLResponse(html_minuta(_reu(db, rid, u)))
