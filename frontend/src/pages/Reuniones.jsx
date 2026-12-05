import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fechaHora } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

export function Reuniones({ usuario }) {
  const { datos, error } = useCarga('/api/reuniones')
  const { datos: cand } = useCarga('/api/reuniones/participantes')
  const [abierto, setAbierto] = useState(false)
  const [f, setF] = useState({ titulo: '', objetivo: '', fecha_hora: '', duracion_estimada_min: 60, modalidad: 'virtual', lugar: '', documentos_previos: '' })
  const [agenda, setAgenda] = useState([{ tema: '', minutos: 15, responsable: '' }])
  const [part, setPart] = useState([])
  const [extra, setExtra] = useState('')
  const nav = useNavigate()
  return (
    <div>
      <Encabezado titulo="Reuniones" sub="Se planifican con objetivo y agenda, se graban, se transcriben con el nombre de quién habla y se resumen en una minuta para la Dirección">
        <button className="btn primary" onClick={() => setAbierto(!abierto)}>Nueva reunión</button>
      </Encabezado>
      {abierto && <div className="card"><h2>Planificar reunión</h2>
        <div className="grid g3">
          <label>Título<input value={f.titulo} onChange={(e) => setF({ ...f, titulo: e.target.value })} /></label>
          <label>Fecha y hora<input type="datetime-local" value={f.fecha_hora} onChange={(e) => setF({ ...f, fecha_hora: e.target.value })} /></label>
          <label>Duración estimada (min)<input type="number" value={f.duracion_estimada_min} onChange={(e) => setF({ ...f, duracion_estimada_min: Number(e.target.value) })} /></label>
          <label>Modalidad<select value={f.modalidad} onChange={(e) => setF({ ...f, modalidad: e.target.value })}><option value="virtual">Virtual (cada uno conectado)</option><option value="presencial">Presencial</option><option value="mixta">Mixta</option></select></label>
          <label>Lugar<input value={f.lugar} onChange={(e) => setF({ ...f, lugar: e.target.value })} /></label>
          <label>Otros destinatarios de la minuta (emails)<input value={extra} onChange={(e) => setExtra(e.target.value)} placeholder="a@desab.com.ar, b@desab.com.ar" /></label>
        </div>
        <label>Objetivo (contra esto se evalúa la reunión)<textarea value={f.objetivo} onChange={(e) => setF({ ...f, objetivo: e.target.value })} /></label>
        <h3>Agenda</h3>
        {agenda.map((a, i) => <div key={i} className="grid g3"><label>Tema<input value={a.tema} onChange={(e) => setAgenda(agenda.map((x, j) => j === i ? { ...x, tema: e.target.value } : x))} /></label>
          <label>Minutos<input type="number" value={a.minutos} onChange={(e) => setAgenda(agenda.map((x, j) => j === i ? { ...x, minutos: Number(e.target.value) } : x))} /></label>
          <label>Responsable<input value={a.responsable} onChange={(e) => setAgenda(agenda.map((x, j) => j === i ? { ...x, responsable: e.target.value } : x))} /></label></div>)}
        <button className="btn" onClick={() => setAgenda([...agenda, { tema: '', minutos: 10, responsable: '' }])}>+ tema</button>
        <label style={{ marginTop: 10 }}>Material previo / detalles<textarea value={f.documentos_previos} onChange={(e) => setF({ ...f, documentos_previos: e.target.value })} /></label>
        <h3>Participantes</h3>
        <div className="grid g3" style={{ maxHeight: 200, overflow: 'auto' }}>{(cand || []).map((c) => <label key={c.id}><input type="checkbox" style={{ width: 'auto' }} checked={part.includes(c.id)}
          onChange={(e) => setPart(e.target.checked ? [...part, c.id] : part.filter((x) => x !== c.id))} /> {c.nombre}</label>)}</div>
        <Accion className="btn primary" onClick={async () => {
          const r = await api.post('/api/reuniones', { ...f, fecha_hora: new Date(f.fecha_hora).toISOString(), agenda: agenda.filter((a) => a.tema), participantes: part,
            destinatarios_extra: extra.split(',').map((x) => x.trim()).filter(Boolean) })
          nav(`/reuniones/${r.id}`)
        }}>Crear y convocar</Accion></div>}
      <Cargando datos={datos} error={error} />
      <div className="card"><Tabla filas={datos} onFila={(r) => nav(`/reuniones/${r.id}`)} cols={[{ t: 'Fecha', k: 'fecha_hora', r: (r) => fechaHora(r.fecha_hora) }, { t: 'Reunión', k: 'titulo' },
        { t: 'Organiza', k: 'organizador' }, { t: 'Participantes', r: (r) => r.participantes.length, n: true }, { t: 'Estado', k: 'estado', r: (r) => <Pill v={r.estado} /> },
        { t: 'Objetivo', r: (r) => r.juicio?.objetivo_cumplido ? <Pill v={r.juicio.objetivo_cumplido === 'si' ? 'ok' : r.juicio.objetivo_cumplido === 'no' ? 'rechazada' : 'pendiente'} /> : '' }]} vacio="Sin reuniones" /></div>
    </div>
  )
}

function useGrabador(rid, sala) {
  const rec = useRef(null), stream = useRef(null), inicio = useRef(null)
  const [grabando, setGrabando] = useState(false)
  const [subidos, setSubidos] = useState(0)
  const [error, setError] = useState(null)
  const empezar = async () => {
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      const nuevo = () => {
        const r = new MediaRecorder(stream.current, { mimeType: MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '' })
        const t0 = new Date()
        r.ondataavailable = async (e) => {
          if (!e.data.size) return
          const fd = new FormData(); fd.append('archivo', e.data, 'tramo.webm'); fd.append('inicio', t0.toISOString())
          fd.append('duracion_s', String((Date.now() - t0) / 1000)); if (sala) fd.append('sala', 'true')
          try { await api.subir(`/api/reuniones/${rid}/audio`, fd); setSubidos((n) => n + 1) } catch (er) { setError(er.message) }
        }
        r.start(); return r
      }
      rec.current = nuevo(); inicio.current = setInterval(() => { rec.current.stop(); rec.current = nuevo() }, 60000) // tramos de 1 minuto
      setGrabando(true)
    } catch (e) { setError('No se pudo usar el micrófono: ' + e.message) }
  }
  const parar = () => { clearInterval(inicio.current); rec.current?.stop(); stream.current?.getTracks().forEach((t) => t.stop()); setGrabando(false) }
  useEffect(() => () => parar(), [])
  return { grabando, subidos, error, empezar, parar }
}

export function ReunionDetalle({ usuario }) {
  const { id } = useParams()
  const { datos: r, error, recargar, setDatos } = useCarga(`/api/reuniones/${id}`)
  const { datos: cfg } = useCarga('/api/config-publica')
  const [tab, setTab] = useState('sala')
  const [consent, setConsent] = useState(false)
  const [sala, setSala] = useState(null)
  const [modoSala, setModoSala] = useState(false)
  const g = useGrabador(id, modoSala)
  const [voces, setVoces] = useState({})
  const [msg, setMsg] = useState(null)
  if (!r) return <Cargando datos={r} error={error} />
  const organiza = usuario.id === r.organizador_id || ['direccion', 'admin'].includes(usuario.rol)
  const vocesSala = [...new Set((r.transcripcion || []).filter((t) => t.hablante_id == null).map((t) => t.hablante))]
  return (
    <div>
      <Encabezado titulo={r.titulo} sub={`${fechaHora(r.fecha_hora)} · ${r.duracion_estimada_min} min estimados · ${r.modalidad}${r.lugar ? ' · ' + r.lugar : ''}`}>
        <Pill v={r.estado} /><Link className="btn" to="/reuniones">Volver</Link>
      </Encabezado>
      <div className="card"><b>Objetivo:</b> {r.objetivo}
        <ol style={{ marginBottom: 0 }}>{r.agenda.map((a, i) => <li key={i}>{a.tema} <span className="muted">· {a.minutos} min{a.responsable ? ` · ${a.responsable}` : ''}</span></li>)}</ol>
        {r.documentos_previos && <p className="small muted" style={{ whiteSpace: 'pre-wrap' }}>{r.documentos_previos}</p>}</div>
      <Tabs actual={tab} onChange={setTab} tabs={[['sala', 'Sala'], ['trans', `Transcripción (${r.transcripcion.length})`], ['minuta', 'Minuta y juicio']]} />
      {tab === 'sala' && <div className="card">
        {['programada', 'en_curso'].includes(r.estado) && !sala && <>
          <p>Al ingresar, la app graba <b>su</b> micrófono con <b>su</b> usuario: así cada frase de la transcripción queda a su nombre.</p>
          <label><input type="checkbox" style={{ width: 'auto' }} checked={consent} onChange={(e) => setConsent(e.target.checked)} /> Acepto que esta reunión se grabe, se transcriba y se envíe la minuta a la Dirección.</label>
          <label><input type="checkbox" style={{ width: 'auto' }} checked={modoSala} onChange={(e) => setModoSala(e.target.checked)} /> Este dispositivo graba la sala para todo el grupo (un solo micrófono)</label>
          <Accion className="btn primary" disabled={!consent} onClick={async () => { const s = await api.post(`/api/reuniones/${id}/ingresar`, { consentimiento: true }); setSala(s); await g.empezar(); recargar() }}>Ingresar y grabar</Accion></>}
        {sala && <>
          <div className="row" style={{ marginBottom: 10 }}>{g.grabando ? <Pill v="trabajando" /> : <Pill v="pendiente" />}
            <span className="small muted">{g.grabando ? `Grabando · ${g.subidos} tramo(s) enviados` : 'Grabación detenida'}</span>
            {g.grabando ? <button className="btn" onClick={g.parar}>Pausar mi micrófono</button> : <button className="btn" onClick={g.empezar}>Reanudar</button>}</div>
          {g.error && <div className="alert bad">{g.error}</div>}
          {r.modalidad !== 'presencial' && cfg && <iframe title="Videollamada" allow="camera; microphone; display-capture" style={{ width: '100%', height: 520, border: 0, borderRadius: 12 }}
            src={`${cfg.jitsi_url}/${sala.sala_virtual}#userInfo.displayName="${encodeURIComponent(usuario.empleado?.nombre || usuario.email)}"`} />}
        </>}
        <h3 style={{ marginTop: 14 }}>Asistencia</h3>
        <Tabla filas={r.participantes.map((p) => ({ ...p, a: r.asistentes.find((x) => x.usuario_id === p.id) }))} cols={[{ t: 'Participante', k: 'nombre' },
          { t: 'Ingresó', r: (p) => p.a ? fechaHora(p.a.ingreso) : <Pill v="ausente" /> }, { t: 'Consentimiento', r: (p) => p.a ? 'sí' : '' }]} />
        <div className="row" style={{ marginTop: 12 }}>
          {organiza && r.estado === 'en_curso' && <Accion className="btn primary" confirmar="Finalizar la reunión para todos" onClick={async () => { g.parar(); setDatos({ ...r, ...(await api.post(`/api/reuniones/${id}/finalizar`)) }) }}>Finalizar reunión</Accion>}
          {organiza && ['finalizada', 'procesada'].includes(r.estado) && <Accion className="btn primary" onClick={async () => { await api.post(`/api/reuniones/${id}/procesar`, { voces }); recargar(); setTab('minuta') }}>Transcribir y generar minuta</Accion>}
        </div>
        {(r.tramos || []).some((t) => t.error) && <div className="alert">{r.tramos.find((t) => t.error).error}</div>}
      </div>}
      {tab === 'trans' && <div className="card">
        {organiza && vocesSala.length > 0 && <><h3>Asignar voces de la grabación de sala</h3><div className="grid g3">{vocesSala.map((v) => <label key={v}>{v}
          <select value={voces[v.replace('Voz ', '')] || ''} onChange={(e) => setVoces({ ...voces, [v.replace('Voz ', '')]: Number(e.target.value) })}><option value="">—</option>
            {r.participantes.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>)}</div>
          <Accion onClick={async () => { await api.post(`/api/reuniones/${id}/procesar`, { voces }); recargar() }}>Aplicar</Accion></>}
        {r.transcripcion.map((t, i) => <p key={i} style={{ margin: '6px 0' }}><span className="muted small">{t.t.slice(11, 19)}</span> <b>{t.hablante}:</b> {t.texto}</p>)}
        {!r.transcripcion.length && <div className="muted">Todavía no hay transcripción.</div>}</div>}
      {tab === 'minuta' && <Minuta r={r} id={id} organiza={organiza} recargar={recargar} msg={msg} setMsg={setMsg} />}
    </div>
  )
}

function Minuta({ r, id, organiza, recargar, msg, setMsg }) {
  const [texto, setTexto] = useState(JSON.stringify({ minuta: r.minuta, juicio: r.juicio }, null, 2))
  const m = r.minuta || {}, j = r.juicio || {}
  const lista = (xs) => (xs || []).map((x, i) => <li key={i}>{typeof x === 'string' ? x : Object.values(x).filter(Boolean).join(' — ')}</li>)
  return <div className="card">
    {!Object.keys(m).length && <div className="muted">La minuta se genera al transcribir.</div>}
    {Object.keys(m).length > 0 && <>
      <div className="grid g3">
        <div className="card kpi"><div className="v">{j.objetivo_cumplido || '—'}</div><div className="l">¿Se cumplió el objetivo?</div></div>
        <div className="card kpi"><div className="v">{j.puntaje ?? '—'}</div><div className="l">Puntaje (1 a 10)</div></div>
        <div className="card kpi"><div className="v">{m.duracion_real_min ?? '—'} / {m.duracion_estimada_min}</div><div className="l">Minutos reales / estimados</div></div></div>
      {j.fundamento && <p><b>Juicio:</b> {j.fundamento}</p>}{j.uso_del_tiempo && <p><b>Uso del tiempo:</b> {j.uso_del_tiempo}</p>}
      <h3>Resumen</h3><p style={{ whiteSpace: 'pre-wrap' }}>{m.resumen}</p>
      <h3>Temas de la agenda</h3><ul>{lista(m.temas)}</ul>
      <h3>Decisiones</h3><ul>{lista(m.decisiones)}</ul>
      <h3>Tareas</h3><ul>{lista(m.tareas)}</ul>
      {m.aportes_por_persona && <><h3>Aportes por persona</h3><ul>{lista(m.aportes_por_persona)}</ul></>}
      <p className="small muted">Asistentes: {(m.asistentes || []).join(', ')} · Ausentes: {(m.ausentes || []).join(', ') || 'ninguno'} · {m.generada_por}</p>
      <div className="row">{organiza && <Accion className="btn primary" onClick={async () => setMsg((await api.post(`/api/reuniones/${id}/enviar`)).enviada_a.join(', '))}>Enviar minuta y transcripción</Accion>}
        <span className="small muted">Destinatarios: {(r.destinatarios || []).join(', ') || 'configure MAIL_DIRECCION'}</span></div>
      {msg && <div className="alert good">Enviada a {msg}</div>}
      {organiza && <details style={{ marginTop: 14 }}><summary>Corregir minuta y juicio</summary>
        <textarea style={{ minHeight: 260 }} value={texto} onChange={(e) => setTexto(e.target.value)} />
        <Accion onClick={async () => { await api.put(`/api/reuniones/${id}/minuta`, JSON.parse(texto)); recargar() }}>Guardar</Accion></details>}
    </>}
  </div>
}
