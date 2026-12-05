"""Carga del convenio colectivo y actualización por acuerdos paritarios.

Flujo: RRHH sube el PDF del acuerdo → el sistema extrae el texto y propone la nueva escala (por lectura
automática de la tabla y, si hay clave de API configurada, con IA) → RRHH revisa y aprueba → se crean las
escalas con su vigencia, los conceptos nuevos (p. ej. sumas no remunerativas) y los retroactivos de los
meses ya liquidados, como novedades para la próxima liquidación. Nada se aplica sin aprobación humana.
"""
import difflib
import io
import json
import os
import re
import unicodedata
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (ActualizacionConvenio, Categoria, ConceptoConvenio, DocumentoConvenio, EscalaSalarial,
                      Liquidacion, Novedad, Recibo, Usuario)
from .engine import D, r2
from .formulas import FormulaInvalida, validar

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_IMPORTE = re.compile(r"\$?\s?(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d{4,}(?:,\d{1,2})?)")
_VIGENCIA = re.compile(r"(?:1\s*[°ºo]?\s*de\s+)?(" + "|".join(MESES) + r")\s+(?:de\s+|del\s+)?(20\d\d)", re.I)


def extraer_texto(contenido: bytes, mime: str) -> str:
    if mime == "application/pdf" or contenido[:4] == b"%PDF":
        from pypdf import PdfReader
        lector = PdfReader(io.BytesIO(contenido))
        return "\n".join((p.extract_text() or "") for p in lector.pages)
    return contenido.decode("utf-8", errors="ignore")


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9 ]+", " ", t).strip()


def _importe(txt: str) -> str:
    return str(Decimal(txt.replace(".", "").replace(",", ".")))


def leer_escala(texto: str, categorias: list[Categoria]) -> dict:
    """Lectura automática: filas 'Categoría ... $ importe [$ importe ...]' y vigencias mencionadas."""
    nombres = {_norm(c.nombre): c.id for c in categorias}
    filas = []
    for linea in texto.splitlines():
        importes = _IMPORTE.findall(linea)
        if not importes:
            continue
        rotulo = _IMPORTE.split(linea)[0].strip(" :-$\t")
        if len(re.sub(r"[^A-Za-zÁÉÍÓÚáéíóúñÑ]", "", rotulo)) < 3:
            continue
        match = difflib.get_close_matches(_norm(rotulo), list(nombres), n=1, cutoff=0.55)
        filas.append({"texto": rotulo[:80], "categoria_id": nombres[match[0]] if match else None,
                      "importes": [_importe(i) for i in importes]})
    vigencias = []
    for mes, anio in _VIGENCIA.findall(texto):
        f = date(int(anio), MESES[mes.lower()], 1).isoformat()
        if f not in vigencias:
            vigencias.append(f)
    return {"filas": filas, "vigencias": vigencias, "conceptos": [],
            "notas": "Lectura automática: revisar cada fila, asignar la categoría y la vigencia de cada columna."}


def leer_con_ia(texto: str, categorias: list[Categoria]) -> dict | None:
    """Extracción con IA (opcional). Requiere ANTHROPIC_API_KEY; si falla, se usa la lectura automática."""
    clave = os.getenv("ANTHROPIC_API_KEY")
    if not clave:
        return None
    import httpx
    lista = "\n".join(f"{c.id}: {c.nombre}" for c in categorias)
    instruccion = (
        "Sos liquidador de sueldos en Argentina. Del acuerdo paritario de abajo extraé SOLO lo que el texto dice, "
        "sin inventar. Devolvé JSON con: vigencias (lista de fechas AAAA-MM-01, una por columna de la escala), "
        "filas (lista de {texto, categoria_id (de la lista o null), importes: [básicos como texto decimal con punto, "
        "uno por vigencia]}), conceptos (sumas no remunerativas o adicionales nuevos: {codigo de 4 dígitos que empiece "
        "con 2 si es no remunerativo o 1 si es remunerativo, nombre, tipo REM|NOREM, formula usando sólo las variables "
        "basico, antiguedad, dias, valor_hora, remunerativo, hijos, mes, vigente_desde, vigente_hasta, base_legal}) "
        "y notas (dudas para que RRHH revise).\n\nCategorías existentes:\n" + lista + "\n\nACUERDO:\n" + texto[:60000])
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
            "x-api-key": clave, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-5"), "max_tokens": 8000,
                  "messages": [{"role": "user", "content": instruccion}]})
        r.raise_for_status()
        contenido = "".join(b.get("text", "") for b in r.json().get("content", []))
        datos = json.loads(contenido[contenido.find("{"): contenido.rfind("}") + 1])
        datos.setdefault("notas", "")
        datos["notas"] = "Extraído con IA: verificar contra el acuerdo antes de aplicar. " + str(datos["notas"])
        return datos
    except Exception:
        return None


def proponer(db: Session, doc: DocumentoConvenio) -> ActualizacionConvenio:
    categorias = list(db.scalars(select(Categoria).where(Categoria.convenio_id == doc.convenio_id)))
    propuesta = leer_con_ia(doc.texto, categorias)
    metodo = "ia" if propuesta else "lectura"
    propuesta = propuesta or leer_escala(doc.texto, categorias)
    act = ActualizacionConvenio(documento_id=doc.id, convenio_id=doc.convenio_id, metodo=metodo, propuesta=propuesta)
    db.add(act)
    db.flush()
    return act


def escala_vigente(db: Session, categoria_id: int, al: date) -> Decimal | None:
    fila = db.scalars(select(EscalaSalarial).where(EscalaSalarial.categoria_id == categoria_id,
                                                   EscalaSalarial.vigente_desde <= al)
                      .order_by(EscalaSalarial.vigente_desde.desc()).limit(1)).first()
    return D(fila.basico) if fila else None


def aplicar(db: Session, act: ActualizacionConvenio, propuesta: dict, usuario: Usuario) -> dict:
    vigencias = [date.fromisoformat(v) for v in propuesta.get("vigencias", [])]
    escalas, conceptos, errores = 0, 0, []
    for fila in propuesta.get("filas", []):
        cat_id = fila.get("categoria_id")
        if not cat_id:
            continue
        for i, imp in enumerate(fila.get("importes", [])):
            if i >= len(vigencias):
                break
            existente = db.scalars(select(EscalaSalarial).where(EscalaSalarial.categoria_id == cat_id,
                                                                EscalaSalarial.vigente_desde == vigencias[i])).first()
            if existente:
                existente.basico, existente.documento_id = D(imp), act.documento_id
            else:
                db.add(EscalaSalarial(categoria_id=cat_id, vigente_desde=vigencias[i], basico=D(imp),
                                      documento_id=act.documento_id))
            escalas += 1
    for c in propuesta.get("conceptos", []):
        try:
            validar(c["formula"])
        except (FormulaInvalida, KeyError) as e:
            errores.append(f"Concepto {c.get('nombre')}: {e}")
            continue
        db.add(ConceptoConvenio(convenio_id=act.convenio_id, codigo=str(c["codigo"])[:10], nombre=c["nombre"][:120],
                                tipo=c.get("tipo", "NOREM"), formula=c["formula"], condicion=c.get("condicion", ""),
                                base_legal=c.get("base_legal", "Acuerdo paritario")[:200],
                                vigente_desde=date.fromisoformat(c["vigente_desde"]) if c.get("vigente_desde") else None,
                                vigente_hasta=date.fromisoformat(c["vigente_hasta"]) if c.get("vigente_hasta") else None,
                                documento_id=act.documento_id))
        conceptos += 1
    db.flush()
    retro = generar_retroactivos(db, act, min(vigencias) if vigencias else None, usuario)
    from datetime import datetime, timezone
    act.estado, act.aplicada_por, act.aplicada_ts = "aplicada", usuario.id, datetime.now(timezone.utc)
    act.propuesta = propuesta
    act.resultado = {"escalas": escalas, "conceptos": conceptos, "retroactivos": retro, "errores": errores}
    return act.resultado


def generar_retroactivos(db: Session, act: ActualizacionConvenio, desde: date | None, usuario: Usuario) -> int:
    """Diferencias de básico (más antigüedad y presentismo) de los meses ya liquidados desde la vigencia."""
    if not desde:
        return 0
    from datetime import datetime, timezone
    from .service import _rangos_mes
    hoy = date.today()
    creadas = 0
    recibos = db.execute(select(Recibo, Liquidacion).join(Liquidacion).where(
        Liquidacion.tipo == "MENSUAL", Liquidacion.estado.in_(["APROBADA_RRHH", "FIRMADA_DIRECCION", "CERRADA"]),
        Liquidacion.periodo >= desde.strftime("%Y-%m"))).all()
    for rec, liq in recibos:
        cat_id = rec.snapshot.get("categoria_id")
        usado = rec.snapshot.get("basico_mensual")
        if not cat_id or usado is None:
            continue
        cat = db.get(Categoria, cat_id)
        if not cat or cat.convenio_id != act.convenio_id:
            continue
        fin = _rangos_mes(liq.periodo)[1]
        nuevo = escala_vigente(db, cat_id, date.fromordinal(fin.toordinal() - 1))
        if nuevo is None or nuevo <= D(usado):
            continue
        dias = Decimal(next((l["cantidad"] for l in rec.lineas if l["codigo"] == "1000"), "30") or "30")
        anios = Decimal(rec.snapshot.get("antiguedad_anios", 0))
        antig_pct = Decimal(rec.snapshot.get("antiguedad_pct", 0))
        pres = Decimal(rec.snapshot.get("presentismo_pct", 0)) if any(
            l["codigo"] == "1020" and l["tipo"] == "REM" for l in rec.lineas) else Decimal(0)
        dif = r2((nuevo - D(usado)) * dias / 30 * (1 + antig_pct * anios / 100) * (1 + pres / 100))
        detalle = f"Retroactivo {liq.periodo} (acuerdo #{act.documento_id})"
        if db.scalar(select(Novedad.id).where(Novedad.empleado_id == rec.empleado_id, Novedad.tipo == "RETRO",
                                              Novedad.detalle == detalle)):
            continue
        db.add(Novedad(empleado_id=rec.empleado_id, tipo="RETRO", fecha=hoy, importe=dif, detalle=detalle,
                       origen="sistema", estado="aprobada", aprobado_por=usuario.id,
                       aprobado_ts=datetime.now(timezone.utc)))
        creadas += 1
    return creadas
