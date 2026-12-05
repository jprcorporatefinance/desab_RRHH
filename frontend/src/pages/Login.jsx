import { useState } from 'react'
import QRCode from 'qrcode'
import { api, deviceId, sesion } from '../api'
import { Campo, Error } from '../components/ui'

export default function Login({ onIngreso }) {
  const [f, setF] = useState({ email: '', password: '', totp: '' })
  const [pideTotp, setPideTotp] = useState(false)
  const [err, setErr] = useState(null)
  const entrar = async (e) => {
    e.preventDefault(); setErr(null)
    try {
      const r = await api.post('/api/auth/login', { ...f, totp: f.totp || null, device_id: deviceId(), device_desc: navigator.userAgent.slice(0, 180) })
      if (r.requiere_totp) { setPideTotp(true); return }
      sesion.token = r.token; sesion.usuario = r.usuario; onIngreso(r.usuario)
    } catch (er) { setErr(er.message) }
  }
  return (
    <div className="login">
      <form className="card" onSubmit={entrar}>
        <div className="brand" style={{ padding: 0, marginBottom: 18 }}><div className="brand-badge">RH</div><div>RRHH DESAB<div className="muted small">Personas, asistencia y sueldos</div></div></div>
        <Error msg={err} />
        <Campo label="Usuario o email" type="text" autoCapitalize="none" autoComplete="username" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} required />
        <Campo label="Clave" type="password" autoComplete="current-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required />
        {pideTotp && <Campo label="Código de la app de autenticación" inputMode="numeric" autoFocus value={f.totp} onChange={(e) => setF({ ...f, totp: e.target.value })} />}
        <button className="btn primary" style={{ width: '100%' }}>Ingresar</button>
        <p className="muted small" style={{ marginTop: 14 }}>Este celular queda asociado a su usuario para fichar. Si cambia de celular, RRHH debe aprobar el nuevo.</p>
      </form>
    </div>
  )
}

export function CambiarClave({ onListo }) {
  const [f, setF] = useState({ actual: '', nueva: '', repetir: '' })
  const [msg, setMsg] = useState(null)
  const guardar = async (e) => {
    e.preventDefault()
    if (f.nueva !== f.repetir) return setMsg({ err: 'Las claves no coinciden' })
    try { await api.post('/api/auth/cambiar-clave', { actual: f.actual, nueva: f.nueva }); setMsg({ ok: 'Clave actualizada' }); onListo?.() }
    catch (er) { setMsg({ err: er.message }) }
  }
  return (
    <form onSubmit={guardar}>
      <h2>Cambiar clave</h2>
      {msg?.err && <div className="alert bad">{msg.err}</div>}{msg?.ok && <div className="alert good">{msg.ok}</div>}
      <Campo label="Clave actual" type="password" value={f.actual} onChange={(e) => setF({ ...f, actual: e.target.value })} />
      <Campo label="Nueva clave (10+ caracteres, mayúsculas, minúsculas y números)" type="password" value={f.nueva} onChange={(e) => setF({ ...f, nueva: e.target.value })} />
      <Campo label="Repetir nueva clave" type="password" value={f.repetir} onChange={(e) => setF({ ...f, repetir: e.target.value })} />
      <button className="btn primary">Guardar</button>
    </form>
  )
}

export function SegundoFactor({ obligatorio, onListo }) {
  const [datos, setDatos] = useState(null)
  const [img, setImg] = useState(null)
  const [codigo, setCodigo] = useState('')
  const [err, setErr] = useState(null)
  const u = sesion.usuario
  if (u?.totp_activo) return <div><h2>Segundo factor</h2><div className="alert good">Activo. Las firmas y aprobaciones piden el código.</div></div>
  const iniciar = async () => { const d = await api.post('/api/auth/totp/iniciar'); setDatos(d); setImg(await QRCode.toDataURL(d.uri)) }
  const activar = async () => {
    try { const r = await api.post('/api/auth/totp/activar', { codigo }); sesion.token = r.token; sesion.usuario = r.usuario; onListo?.(r.usuario) }
    catch (e) { setErr(e.message) }
  }
  return (
    <div>
      <h2>Segundo factor de seguridad</h2>
      {obligatorio && <div className="alert">Su rol firma y aprueba: tiene que activar el segundo factor para continuar.</div>}
      <p className="muted">Use Google Authenticator, Microsoft Authenticator o similar.</p>
      {!datos ? <button className="btn primary" onClick={iniciar}>Configurar</button> : (
        <div>
          <img src={img} alt="Código QR para la app de autenticación" style={{ width: 200 }} />
          <p className="small muted">Clave manual: <code>{datos.secreto}</code></p>
          <Error msg={err} />
          <Campo label="Código de 6 dígitos" inputMode="numeric" value={codigo} onChange={(e) => setCodigo(e.target.value)} />
          <button className="btn primary" onClick={activar}>Activar</button>
        </div>)}
    </div>
  )
}
