"""Comunicación interna (portado de la app «Personas»): muro, anuncios, encuestas, me gusta, comentarios,
cumpleaños y aniversarios, y el organigrama navegable por jefe directo.

- Cualquier persona publica posts y comenta; anuncios y encuestas los publica RRHH (o admin).
- Un anuncio fijado queda arriba. `area` vacía = para toda la empresa; con área, sólo esa área (y RRHH).
- El organigrama muestra nombre, puesto, área y sucursal: nada de datos personales ni sueldos.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Comentario, Empleado, OpcionEncuesta, Publicacion, Reaccion, Usuario, Voto
from ..security import auditar, ip_de, usuario_actual

router = APIRouter(prefix="/api", tags=["comunicacion"])
POR_PAGINA = 15
PUBLICA_RRHH = ("rrhh", "admin", "direccion")


def _sin_kiosco(u: Usuario = Depends(usuario_actual)) -> Usuario:
    if u.rol == "kiosco":
        raise HTTPException(403, "El kiosco sólo muestra el QR")
    return u


def _area(u: Usuario) -> str:
    e = u.empleado
    return (e.puesto.area if e and e.puesto else "") or ""


def _nombre(db: Session, uid: int) -> str:
    x = db.get(Usuario, uid)
    if not x:
        return f"Usuario {uid}"
    return x.nombre or (x.empleado.nombre_completo if x.empleado else x.email)


@router.get("/muro")
def muro(pagina: int = 0, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    q = select(Publicacion)
    if u.rol not in PUBLICA_RRHH:
        q = q.where((Publicacion.area == "") | (Publicacion.area == _area(u)))
    pubs = db.scalars(q.order_by(Publicacion.fijada.desc(), Publicacion.creada.desc())
                      .limit(POR_PAGINA).offset(max(0, pagina) * POR_PAGINA)).all()
    out = []
    for p in pubs:
        d = {"id": p.id, "tipo": p.tipo, "titulo": p.titulo, "cuerpo": p.cuerpo, "area": p.area, "fijada": p.fijada,
             "creada": p.creada.isoformat() if p.creada else None, "autor_id": p.autor_id, "autor": _nombre(db, p.autor_id),
             "puede_borrar": p.autor_id == u.id or u.rol in PUBLICA_RRHH,
             "me_gusta": db.scalar(select(func.count()).select_from(Reaccion).where(Reaccion.publicacion_id == p.id)),
             "me_gusto": db.scalar(select(Reaccion.id).where(Reaccion.publicacion_id == p.id,
                                                             Reaccion.usuario_id == u.id)) is not None,
             "comentarios": [{"id": c.id, "cuerpo": c.cuerpo, "creado": c.creado.isoformat() if c.creado else None,
                              "autor": _nombre(db, c.autor_id)}
                             for c in db.scalars(select(Comentario).where(Comentario.publicacion_id == p.id)
                                                 .order_by(Comentario.creado))]}
        if p.tipo == "encuesta":
            d["opciones"] = [{"id": o.id, "texto": o.texto,
                              "votos": db.scalar(select(func.count()).select_from(Voto).where(Voto.opcion_id == o.id))}
                             for o in db.scalars(select(OpcionEncuesta).where(OpcionEncuesta.publicacion_id == p.id)
                                                 .order_by(OpcionEncuesta.orden))]
            d["mi_voto"] = db.scalar(select(Voto.opcion_id).where(Voto.publicacion_id == p.id, Voto.usuario_id == u.id))
        out.append(d)
    return {"publicaciones": out, "hay_mas": len(pubs) == POR_PAGINA, "puede_anunciar": u.rol in PUBLICA_RRHH}


class PublicacionIn(BaseModel):
    cuerpo: str
    titulo: str = ""
    tipo: str = "post"
    area: str = ""
    fijada: bool = False
    opciones: list[str] = []


@router.post("/muro")
def publicar(datos: PublicacionIn, request: Request, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    if datos.tipo not in ("post", "anuncio", "encuesta"):
        raise HTTPException(400, "Tipo inválido")
    if datos.tipo in ("anuncio", "encuesta") and u.rol not in PUBLICA_RRHH:
        raise HTTPException(403, "Los anuncios y encuestas los publica RRHH")
    if not datos.cuerpo.strip():
        raise HTTPException(400, "La publicación está vacía")
    opciones = [o.strip()[:200] for o in datos.opciones if o.strip()]
    if datos.tipo == "encuesta" and len(opciones) < 2:
        raise HTTPException(400, "Una encuesta necesita al menos dos opciones")
    p = Publicacion(autor_id=u.id, tipo=datos.tipo, titulo=datos.titulo.strip()[:200], cuerpo=datos.cuerpo.strip()[:5000],
                    area=datos.area.strip()[:80], fijada=bool(datos.fijada and u.rol in PUBLICA_RRHH))
    db.add(p)
    db.flush()
    for i, o in enumerate(opciones if datos.tipo == "encuesta" else []):
        db.add(OpcionEncuesta(publicacion_id=p.id, texto=o, orden=i))
    auditar(db, u, "publica", "publicacion", p.id, despues={"tipo": p.tipo, "titulo": p.titulo}, ip=ip_de(request))
    db.commit()
    return {"id": p.id}


@router.delete("/muro/{pid}")
def borrar(pid: int, request: Request, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    p = db.get(Publicacion, pid)
    if not p:
        raise HTTPException(404, "No existe")
    if p.autor_id != u.id and u.rol not in PUBLICA_RRHH:
        raise HTTPException(403, "Sólo el autor o RRHH")
    for modelo in (Voto, Reaccion, Comentario):
        for x in db.scalars(select(modelo).where(modelo.publicacion_id == pid)):
            db.delete(x)
    for o in db.scalars(select(OpcionEncuesta).where(OpcionEncuesta.publicacion_id == pid)):
        db.delete(o)
    db.flush()
    db.delete(p)
    auditar(db, u, "borra_publicacion", "publicacion", pid, antes={"tipo": p.tipo, "titulo": p.titulo, "cuerpo": p.cuerpo},
            ip=ip_de(request))
    db.commit()
    return {"ok": True}


def _visible(db: Session, u: Usuario, pid: int) -> Publicacion:
    p = db.get(Publicacion, pid)
    if not p or (p.area and u.rol not in PUBLICA_RRHH and p.area != _area(u)):
        raise HTTPException(404, "No existe")
    return p


@router.post("/muro/{pid}/me-gusta")
def me_gusta(pid: int, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    _visible(db, u, pid)
    r = db.scalars(select(Reaccion).where(Reaccion.publicacion_id == pid, Reaccion.usuario_id == u.id)).first()
    if r:
        db.delete(r)
    else:
        db.add(Reaccion(publicacion_id=pid, usuario_id=u.id))
    db.commit()
    return {"me_gusto": r is None}


class ComentarioIn(BaseModel):
    cuerpo: str


@router.post("/muro/{pid}/comentarios")
def comentar(pid: int, c: ComentarioIn, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    _visible(db, u, pid)
    if not c.cuerpo.strip():
        raise HTTPException(400, "Comentario vacío")
    db.add(Comentario(publicacion_id=pid, autor_id=u.id, cuerpo=c.cuerpo.strip()[:2000]))
    db.commit()
    return {"ok": True}


class VotoIn(BaseModel):
    opcion_id: int


@router.post("/muro/{pid}/votar")
def votar(pid: int, v: VotoIn, u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    _visible(db, u, pid)
    if not db.scalar(select(OpcionEncuesta.id).where(OpcionEncuesta.id == v.opcion_id, OpcionEncuesta.publicacion_id == pid)):
        raise HTTPException(400, "Opción inválida")
    voto = db.scalars(select(Voto).where(Voto.publicacion_id == pid, Voto.usuario_id == u.id)).first()
    if voto:
        voto.opcion_id = v.opcion_id
    else:
        db.add(Voto(publicacion_id=pid, usuario_id=u.id, opcion_id=v.opcion_id))
    db.commit()
    return {"ok": True}


def celebraciones_proximas(db: Session, dias: int = 14, hoy: date | None = None) -> dict:
    hoy = hoy or date.today()
    gente = db.scalars(select(Empleado).where(Empleado.activo)).all()
    cumples, aniversarios = [], []
    for k in range(dias):
        d = hoy + timedelta(days=k)
        for e in gente:
            base = {"id": e.id, "nombre": f"{e.nombre} {e.apellido}", "puesto": e.puesto.nombre if e.puesto else "",
                    "fecha": d.isoformat(), "en_dias": k}
            if e.fecha_nacimiento and (e.fecha_nacimiento.month, e.fecha_nacimiento.day) == (d.month, d.day):
                cumples.append(base)
            if e.fecha_ingreso and (e.fecha_ingreso.month, e.fecha_ingreso.day) == (d.month, d.day) \
                    and e.fecha_ingreso.year < d.year:
                aniversarios.append({**base, "anios": d.year - e.fecha_ingreso.year})
    return {"cumpleanios": cumples, "aniversarios": aniversarios}


@router.get("/celebraciones")
def celebraciones(u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    return celebraciones_proximas(db)


@router.get("/organigrama")
def organigrama(u: Usuario = Depends(_sin_kiosco), db: Session = Depends(get_db)):
    """Lista plana con jefe_id: el frontend arma el árbol. Sólo datos laborales públicos dentro de la empresa."""
    gente = db.scalars(select(Empleado).where(Empleado.activo).order_by(Empleado.apellido, Empleado.nombre)).all()
    return [{"id": e.id, "nombre": f"{e.nombre} {e.apellido}", "puesto": e.puesto.nombre if e.puesto else "",
             "area": e.puesto.area if e.puesto else "", "sucursal": e.sucursal.nombre if e.sucursal else "",
             "jefe_id": e.jefe_id, "email": e.email} for e in gente]
