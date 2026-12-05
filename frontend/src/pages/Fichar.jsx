import { useEffect, useRef, useState } from 'react'
import QRCode from 'qrcode'
import { api, deviceId, fechaHora } from '../api'
import { Error, Pill, useCarga } from '../components/ui'

function ubicacion() {
  return new Promise((ok) => {
    if (!navigator.geolocation) return ok(null)
    navigator.geolocation.getCurrentPosition(
      (p) => ok({ lat: p.coords.latitude, lon: p.coords.longitude, precision_m: p.coords.accuracy }),
      () => ok(null), { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 })
  })
}

function aBase64(file) {
  return new Promise((ok) => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(file) })
}

export default function Fichar() {
  const qs = new URLSearchParams(location.search)
  const qr = { sucursal_qr: qs.get('s') ? Number(qs.get('s')) : null, codigo_qr: qs.get('c') }
  const { datos: est, error, recargar } = useCarga('/api/asistencia/estado')
  const [hora, setHora] = useState(new Date())
  const [res, setRes] = useState(null)
  const [err, setErr] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  const selfie = useRef()
  const { datos: mias, recargar: recargarMias } = useCarga('/api/asistencia/mis-fichadas?dias=7')
  useEffect(() => { const t = setInterval(() => setHora(new Date()), 1000); return () => clearInterval(t) }, [])

  const fichar = async (fotoB64 = null) => {
    setOcupado(true); setErr(null); setRes(null)
    try {
      const gps = await ubicacion()
      const r = await api.post('/api/asistencia/fichar', { tipo: est.proxima, ...(gps || {}), ...qr, device_id: deviceId(), selfie_b64: fotoB64 })
      setRes(r); recargar(); recargarMias()
      if (qr.codigo_qr) history.replaceState(null, '', '/fichar')
    } catch (e) { setErr(e.message) } finally { setOcupado(false) }
  }
  const iniciar = () => (est?.pedir_selfie ? selfie.current.click() : fichar())

  if (error) return <Error msg={error} />
  if (!est) return <div className="muted">Cargando…</div>
  const entrada = est.proxima === 'E'
  return (
    <div className="fichar">
      <div className="card">
        <div className="muted">{hora.toLocaleDateString('es-AR', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
        <div className="reloj">{hora.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })}</div>
        <div className="muted" style={{ marginBottom: 16 }}>{est.sucursal.nombre}</div>
        {est.requiere_qr && !qr.codigo_qr && <div className="alert">Escaneá con la cámara el QR de la tablet de la sucursal: abre esta pantalla lista para fichar.</div>}
        {qr.codigo_qr && <div className="alert good">QR de sucursal leído. Fichá ahora: el código vence en segundos.</div>}
        <Error msg={err} />
        <button className="btn primary big" disabled={ocupado} onClick={iniciar}>{ocupado ? 'Registrando…' : entrada ? 'Fichar ENTRADA' : 'Fichar SALIDA'}</button>
        <input ref={selfie} type="file" accept="image/*" capture="user" style={{ display: 'none' }}
          onChange={async (e) => { if (e.target.files[0]) fichar(await aBase64(e.target.files[0])) }} />
        {est.pedir_selfie && <p className="small muted">Esta vez se pide una foto (control aleatorio).</p>}
        {res && (
          <div className="checks">
            <div><b>{res.tipo === 'E' ? 'Entrada' : 'Salida'} {fechaHora(res.ts)}</b> <Pill v={res.estado} /></div>
            <div>{res.dentro_geocerca ? '✓' : '✗'} Ubicación {res.distancia_m != null ? `(${res.distancia_m} m de la sucursal)` : '(sin GPS)'}</div>
            <div>{res.qr_ok ? '✓' : '✗'} QR de la sucursal</div>
            <div>{res.dispositivo_ok ? '✓' : '✗'} Celular registrado</div>
            <div>{res.red_ok ? '✓' : '·'} Red de la sucursal</div>
            {res.observacion && <div className="muted small">{res.observacion}</div>}
          </div>)}
      </div>
      <div className="card" style={{ textAlign: 'left' }}>
        <h3>Mis últimas fichadas</h3>
        {(mias || []).slice(0, 10).map((f) => <div key={f.id} className="row small" style={{ padding: '4px 0' }}>
          <b style={{ width: 60 }}>{f.tipo === 'E' ? 'Entrada' : 'Salida'}</b><span>{fechaHora(f.ts)}</span><span className="spacer" /><Pill v={f.estado} /></div>)}
      </div>
    </div>
  )
}

export function Kiosco({ usuario }) {
  const [d, setD] = useState(null)
  const [img, setImg] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    const traer = async () => {
      try {
        const r = await api.get(`/api/asistencia/qr/${usuario.sucursal_kiosco_id}`)
        setD(r); setImg(await QRCode.toDataURL(r.url, { width: 520, margin: 1 })); setErr(null)
      } catch (e) { setErr(e.message) }
    }
    traer(); const t = setInterval(traer, 5000); return () => clearInterval(t)
  }, [usuario.sucursal_kiosco_id])
  return (
    <div className="kiosco">
      <div>
        <h1>{d?.sucursal || 'Sucursal'}</h1>
        <p className="muted">Escaneá con la cámara de tu celular para fichar</p>
        <Error msg={err} />
        {img && <img src={img} alt="QR para fichar" style={{ width: 'min(80vw, 520px)' }} />}
        <div className="muted">El código cambia cada 30 segundos{d ? ` · vence en ${d.vence_en_s} s` : ''}</div>
      </div>
    </div>
  )
}
