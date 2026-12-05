"""Recibos de sueldo en PDF (art. 140 LCT) con firma del empleador, aprobación del Directorio,
conformidad del empleado y código QR de verificación pública."""
import hashlib
import io
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from ..config import settings
from ..models import Liquidacion, Recibo
from ..security import firmar
from .engine import numero_a_letras

VERDE = colors.HexColor("#14463A")
GRIS = colors.HexColor("#5B6470")
LINEA = colors.HexColor("#D9DDE3")
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _pesos(x) -> str:
    v = Decimal(str(x))
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < 0 else "") + s


def _periodo_texto(liq: Liquidacion) -> str:
    anio, mes = liq.periodo.split("-")
    base = f"{MESES[int(mes) - 1].capitalize()} {anio}"
    return f"SAC {'1er' if int(mes) <= 6 else '2do'} semestre {anio}" if liq.tipo == "SAC" else base


def generar_pdf(rec: Recibo, liq: Liquidacion, deposito: dict, directorio: str | None,
                firmado_ts: datetime | None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Recibo {rec.snapshot['legajo']} {liq.periodo}")
    W, H = A4
    x0, x1 = 16 * mm, W - 16 * mm
    y = H - 18 * mm
    s = rec.snapshot

    c.setFillColor(VERDE)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(x0, y, settings.empleador_razon_social)
    c.setFont("Helvetica", 8.5)
    c.setFillColor(GRIS)
    c.drawString(x0, y - 12, f"CUIT {settings.empleador_cuit} · {settings.empleador_domicilio}")
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(x1, y, "RECIBO DE HABERES")
    c.setFont("Helvetica", 9)
    c.drawRightString(x1, y - 12, f"Período: {_periodo_texto(liq)} · Liquidación N° {liq.numero}")

    y -= 30
    c.setStrokeColor(LINEA)
    c.line(x0, y, x1, y)
    y -= 14
    datos = [("Apellido y nombre", s["nombre"]), ("CUIL", s["cuil"]), ("Legajo", s["legajo"]),
             ("Ingreso", s["ingreso"]), ("Sucursal", s.get("sucursal", "")), ("Puesto", s.get("puesto", "")),
             ("Convenio", s.get("convenio", "")), ("Categoría", s.get("categoria", "")),
             ("Obra social", s.get("obra_social", "")), ("Fecha de pago", liq.fecha_pago.isoformat() if liq.fecha_pago else "")]
    for i, (k, v) in enumerate(datos):
        col = x0 if i % 2 == 0 else x0 + (x1 - x0) / 2
        fila = y - (i // 2) * 13
        c.setFont("Helvetica", 7.5)
        c.setFillColor(GRIS)
        c.drawString(col, fila, k.upper())
        c.setFont("Helvetica", 9)
        c.setFillColor(colors.black)
        c.drawString(col + 32 * mm, fila, str(v)[:48])
    y -= 13 * 5 + 6

    cols = [x0, x0 + 14 * mm, x0 + 92 * mm, x0 + 112 * mm, x0 + 136 * mm, x0 + 158 * mm]
    c.setFillColor(colors.HexColor("#F1F4F2"))
    c.rect(x0, y - 4, x1 - x0, 14, stroke=0, fill=1)
    c.setFillColor(VERDE)
    c.setFont("Helvetica-Bold", 7.5)
    for txt, xx, der in (("CÓD.", cols[0] + 2, False), ("CONCEPTO", cols[1], False), ("CANT.", cols[3] - 4, True),
                         ("REMUNERATIVO", cols[4] - 2, True), ("NO REMUN.", cols[5] - 2, True),
                         ("DESCUENTOS", x1 - 2, True)):
        (c.drawRightString if der else c.drawString)(xx, y, txt)
    y -= 16
    c.setFont("Helvetica", 8.5)
    c.setFillColor(colors.black)
    for l in rec.lineas:
        if y < 70 * mm:
            c.showPage()
            y = H - 20 * mm
            c.setFont("Helvetica", 8.5)
        imp = Decimal(l["importe"])
        c.drawString(cols[0] + 2, y, l["codigo"])
        c.drawString(cols[1], y, l["descripcion"][:52])
        if l["cantidad"]:
            c.drawRightString(cols[3] - 4, y, f"{l['cantidad']} {l['unidad']}"[:16])
        if l["tipo"] == "REM":
            c.drawRightString(cols[4] - 2, y, _pesos(imp))
        elif l["tipo"] in ("NOREM", "NOREM_DEV"):
            c.drawRightString(cols[5] - 2, y, _pesos(imp))
        elif l["tipo"] == "DESC":
            c.drawRightString(x1 - 2, y, _pesos(imp))
        y -= 12

    y -= 2
    c.line(x0, y + 6, x1, y + 6)
    c.setFont("Helvetica-Bold", 8.5)
    devol = sum((Decimal(l["importe"]) for l in rec.lineas if l["tipo"] == "NOREM_DEV"), Decimal(0))
    c.drawString(cols[1], y - 4, "TOTALES")
    c.drawRightString(cols[4] - 2, y - 4, _pesos(rec.remunerativo))
    c.drawRightString(cols[5] - 2, y - 4, _pesos(Decimal(rec.no_remunerativo) + devol))
    c.drawRightString(x1 - 2, y - 4, _pesos(rec.descuentos))
    y -= 26
    c.setFillColor(VERDE)
    c.roundRect(x1 - 70 * mm, y - 8, 70 * mm, 22, 4, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(x1 - 67 * mm, y, "NETO A COBRAR")
    c.drawRightString(x1 - 3 * mm, y, f"$ {_pesos(rec.neto)}")
    c.setFillColor(colors.black)
    # importe en letras: en el espacio libre a la izquierda del recuadro del neto, en dos renglones si no entra
    from reportlab.lib.utils import simpleSplit
    ancho = (x1 - 70 * mm) - x0 - 3 * mm
    tam = 8.5
    renglones = simpleSplit(numero_a_letras(Decimal(rec.neto)), "Helvetica", tam, ancho)
    if len(renglones) > 2:
        tam = 7
        renglones = simpleSplit(numero_a_letras(Decimal(rec.neto)), "Helvetica", tam, ancho)
    c.setFont("Helvetica", tam)
    for i, r in enumerate(renglones[:3]):
        c.drawString(x0, y + (4 if len(renglones) > 1 else 0) - i * (tam + 1.5), r)
    y -= 22 + max(0, len(renglones) - 2) * (tam + 1.5)
    c.setFont("Helvetica", 7.5)
    c.setFillColor(GRIS)
    cbu = s.get("cbu") or "-"
    c.drawString(x0, y, f"Acreditado en CBU {cbu}. Último depósito de aportes: período {deposito.get('periodo') or '-'}, "
                        f"fecha {deposito.get('fecha') or '-'}, banco {deposito.get('banco') or '-'}.")

    # Bloque de firmas
    y = 52 * mm
    c.setStrokeColor(LINEA)
    c.line(x0, y + 8 * mm, x1, y + 8 * mm)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 8)
    c.drawString(x0, y + 3 * mm, "FIRMA DEL EMPLEADOR")
    c.drawString(x0 + 62 * mm, y + 3 * mm, "APROBACIÓN DEL DIRECTORIO")
    c.drawString(x0 + 124 * mm, y + 3 * mm, "VERIFICACIÓN")
    c.setFont("Helvetica", 7.5)
    c.setFillColor(GRIS)
    c.drawString(x0, y - 2 * mm, settings.empleador_razon_social)
    c.drawString(x0, y - 6 * mm, "Firmado electrónicamente (RSA-PSS SHA-256)")
    c.drawString(x0, y - 10 * mm, f"Código: {rec.codigo_verificacion}")
    if directorio:
        c.drawString(x0 + 62 * mm, y - 2 * mm, directorio[:40])
        c.drawString(x0 + 62 * mm, y - 6 * mm, firmado_ts.strftime("%d/%m/%Y %H:%M UTC") if firmado_ts else "")
    else:
        c.drawString(x0 + 62 * mm, y - 2 * mm, "Pendiente")
    url = f"{settings.public_base_url.rstrip('/')}/verificar/{rec.codigo_verificacion}"
    widget = qr.QrCodeWidget(url)
    b = widget.getBounds()
    d = Drawing(24 * mm, 24 * mm, transform=[24 * mm / (b[2] - b[0]), 0, 0, 24 * mm / (b[3] - b[1]), 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, x1 - 26 * mm, y - 18 * mm)
    c.setFont("Helvetica", 7)
    c.drawString(x0 + 124 * mm, y - 2 * mm, "Escanee el QR para")
    c.drawString(x0 + 124 * mm, y - 6 * mm, "verificar el recibo")
    c.drawString(x0, 16 * mm, "Conformidad del empleado: se registra al firmar en la plataforma (fecha, hora e IP).")
    c.showPage()
    c.save()
    return buf.getvalue()


def emitir(rec: Recibo, liq: Liquidacion, deposito: dict, directorio: str | None, firmado_ts: datetime | None,
           carpeta: Path) -> None:
    """Genera el PDF definitivo, lo guarda y lo firma con la clave del empleador."""
    pdf = generar_pdf(rec, liq, deposito, directorio, firmado_ts)
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{liq.periodo}_{liq.tipo}_{liq.numero}_{rec.snapshot['legajo']}.pdf"
    ruta.write_bytes(pdf)
    rec.pdf_ruta = str(ruta)
    rec.pdf_sha256 = hashlib.sha256(pdf).hexdigest()
    rec.firma_empleador = firmar(rec.pdf_sha256.encode())
    rec.firma_directorio_por = directorio
    rec.firma_directorio_ts = firmado_ts
