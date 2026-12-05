import { useMemo, useState } from 'react'
import { api, fecha, fechaHora } from '../api'
import { Accion, Cargando, Encabezado, Selector, useCarga } from '../components/ui'

// ---------------------------------------------------------------- muro: posts, anuncios, encuestas, cumpleaños
function Celebraciones() {
  const { datos } = useCarga('/api/celebraciones')
  if (!datos) return null
  const cuando = (x) => x.en_dias === 0 ? 'hoy' : x.en_dias === 1 ? 'mañana' : fecha(x.fecha)
  return (
    <div className="card">
      <h2>Próximos 14 días</h2>
      <h3>Cumpleaños</h3>
      {datos.cumpleanios.length ? datos.cumpleanios.map((c) => <div key={'c' + c.id} className="small">{c.nombre} <span className="muted">· {cuando(c)}</span></div>)
        : <div className="muted small">Sin cumpleaños cargados en estos días.</div>}
      <h3 style={{ marginTop: 12 }}>Aniversarios en DESAB</h3>
      {datos.aniversarios.length ? datos.aniversarios.map((c) => <div key={'a' + c.id} className="small">{c.nombre} cumple {c.anios} {c.anios === 1 ? 'año' : 'años'} <span className="muted">· {cuando(c)}</span></div>)
        : <div className="muted small">Sin aniversarios en estos días.</div>}
    </div>
  )
}

function NuevaPublicacion({ puedeAnunciar, onListo }) {
  const [v, setV] = useState({ tipo: 'post', titulo: '', cuerpo: '', area: '', fijada: false, opciones: '' })
  const set = (k, x) => setV((a) => ({ ...a, [k]: x }))
  return (
    <div className="card">
      <h2>Publicar</h2>
      {puedeAnunciar && <div className="grid g3">
        <Selector label="Tipo" value={v.tipo} onChange={(e) => set('tipo', e.target.value)} opciones={[['post', 'Publicación'], ['anuncio', 'Anuncio de RRHH'], ['encuesta', 'Encuesta']]} />
        <label>Para el área (vacío = toda la empresa)<input value={v.area} onChange={(e) => set('area', e.target.value)} placeholder="Ej.: Gerencia de Logística" /></label>
        <label><input type="checkbox" style={{ width: 'auto' }} checked={v.fijada} onChange={(e) => set('fijada', e.target.checked)} /> Fijar arriba</label>
      </div>}
      {v.tipo !== 'post' && <label>Título<input value={v.titulo} onChange={(e) => set('titulo', e.target.value)} /></label>}
      <label>{v.tipo === 'encuesta' ? 'Pregunta' : 'Texto'}<textarea style={{ fontFamily: 'inherit', fontSize: 14 }} value={v.cuerpo} onChange={(e) => set('cuerpo', e.target.value)} /></label>
      {v.tipo === 'encuesta' && <label>Opciones (una por línea)<textarea style={{ fontFamily: 'inherit', fontSize: 14 }} value={v.opciones} onChange={(e) => set('opciones', e.target.value)} /></label>}
      <Accion className="btn primary" onClick={async () => {
        await api.post('/api/muro', { ...v, opciones: v.opciones.split('\n') })
        setV({ tipo: 'post', titulo: '', cuerpo: '', area: '', fijada: false, opciones: '' }); onListo()
      }}>Publicar</Accion>
    </div>
  )
}

function Publicacion({ p, recargar }) {
  const [com, setCom] = useState('')
  const total = (p.opciones || []).reduce((a, o) => a + o.votos, 0)
  return (
    <div className="card">
      <div className="row"><strong>{p.titulo || p.autor}</strong>
        {p.tipo !== 'post' && <span className="pill">{p.tipo === 'anuncio' ? 'Anuncio' : 'Encuesta'}</span>}
        {p.fijada && <span className="pill warn">Fijado</span>}{p.area && <span className="pill gray">{p.area}</span>}
        <span className="spacer" /><span className="muted small">{p.titulo ? `${p.autor} · ` : ''}{fechaHora(p.creada)}</span></div>
      <p style={{ whiteSpace: 'pre-wrap' }}>{p.cuerpo}</p>
      {p.tipo === 'encuesta' && <div>{p.opciones.map((o) => (
        <div key={o.id} className="row" style={{ marginBottom: 6 }}>
          <button className={`btn ${p.mi_voto === o.id ? 'primary' : ''}`} onClick={async () => { await api.post(`/api/muro/${p.id}/votar`, { opcion_id: o.id }); recargar() }}>{o.texto}</button>
          <span className="muted small">{o.votos} {o.votos === 1 ? 'voto' : 'votos'}{total ? ` · ${Math.round(o.votos * 100 / total)} %` : ''}</span>
        </div>))}</div>}
      <div className="row">
        <button className="btn" onClick={async () => { await api.post(`/api/muro/${p.id}/me-gusta`); recargar() }}>{p.me_gusto ? '♥' : '♡'} Me gusta · {p.me_gusta}</button>
        {p.puede_borrar && <Accion className="btn danger" confirmar="¿Borrar la publicación?" onClick={async () => { await api.del(`/api/muro/${p.id}`); recargar() }}>Borrar</Accion>}
      </div>
      {p.comentarios.map((c) => <div key={c.id} className="small" style={{ marginTop: 8 }}><strong>{c.autor}</strong> <span className="muted">{fechaHora(c.creado)}</span><div>{c.cuerpo}</div></div>)}
      <div className="row" style={{ marginTop: 8 }}>
        <input style={{ flex: 1, width: 'auto' }} placeholder="Comentar…" value={com} onChange={(e) => setCom(e.target.value)} />
        <Accion onClick={async () => { if (!com.trim()) return; await api.post(`/api/muro/${p.id}/comentarios`, { cuerpo: com }); setCom(''); recargar() }}>Comentar</Accion>
      </div>
    </div>
  )
}

export function Muro() {
  const [pagina, setPagina] = useState(0)
  const { datos, error, recargar } = useCarga(`/api/muro?pagina=${pagina}`)
  return (
    <div>
      <Encabezado titulo="Muro" sub="Novedades de la empresa, anuncios y encuestas de RRHH, cumpleaños y aniversarios." />
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 1fr)' }}>
        <div>
          <NuevaPublicacion puedeAnunciar={datos?.puede_anunciar} onListo={() => { setPagina(0); recargar() }} />
          <Cargando datos={datos} error={error} />
          {datos?.publicaciones.map((p) => <Publicacion key={p.id} p={p} recargar={recargar} />)}
          {datos && !datos.publicaciones.length && <div className="card muted">Todavía no hay publicaciones.</div>}
          <div className="row">{pagina > 0 && <button className="btn" onClick={() => setPagina(pagina - 1)}>Más nuevas</button>}
            {datos?.hay_mas && <button className="btn" onClick={() => setPagina(pagina + 1)}>Más viejas</button>}</div>
        </div>
        <div><Celebraciones /></div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- organigrama desplegable por jefe directo
function Nodo({ p, hijos, abiertos, alternar, nivel }) {
  const h = hijos[p.id] || []
  const abierto = abiertos.has(p.id)
  return (
    <div style={{ marginLeft: nivel ? 18 : 0, borderLeft: nivel ? '1px solid var(--line)' : 0, paddingLeft: nivel ? 10 : 0 }}>
      <div className="row" style={{ padding: '4px 0' }}>
        {h.length ? <button className="btn" style={{ padding: '0 8px' }} onClick={() => alternar(p.id)}>{abierto ? '−' : '+'}</button> : <span style={{ width: 30 }} />}
        <div><strong>{p.nombre}</strong> <span className="muted small">· {p.puesto}{p.sucursal ? ` · ${p.sucursal}` : ''}</span>
          {h.length > 0 && <span className="pill gray" style={{ marginLeft: 6 }}>{h.length} a cargo</span>}</div>
      </div>
      {abierto && h.map((x) => <Nodo key={x.id} p={x} hijos={hijos} abiertos={abiertos} alternar={alternar} nivel={nivel + 1} />)}
    </div>
  )
}

export function Organigrama() {
  const { datos, error } = useCarga('/api/organigrama')
  const [buscar, setBuscar] = useState('')
  const [abiertos, setAbiertos] = useState(new Set())
  const { raices, hijos } = useMemo(() => {
    const hijos = {}; const ids = new Set((datos || []).map((p) => p.id))
    ;(datos || []).forEach((p) => { if (p.jefe_id && ids.has(p.jefe_id)) (hijos[p.jefe_id] ||= []).push(p) })
    return { hijos, raices: (datos || []).filter((p) => !p.jefe_id || !ids.has(p.jefe_id)) }
  }, [datos])
  const alternar = (id) => setAbiertos((a) => { const n = new Set(a); n.has(id) ? n.delete(id) : n.add(id); return n })
  const q = buscar.trim().toLowerCase()
  const encontrados = q ? (datos || []).filter((p) => `${p.nombre} ${p.puesto} ${p.area} ${p.sucursal}`.toLowerCase().includes(q)) : []
  const porId = Object.fromEntries((datos || []).map((p) => [p.id, p]))
  return (
    <div>
      <Encabezado titulo="Organigrama" sub="Quién es quién y a quién reporta. Tocá + para abrir cada equipo.">
        <button className="btn" onClick={() => setAbiertos(new Set(Object.keys(hijos).map(Number)))}>Abrir todo</button>
        <button className="btn" onClick={() => setAbiertos(new Set())}>Cerrar todo</button>
      </Encabezado>
      <Cargando datos={datos} error={error} />
      <div className="card"><input placeholder="Buscar persona, puesto, área o sucursal…" value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        {q && <div style={{ marginTop: 10 }}>{encontrados.map((p) => <div key={p.id} className="small" style={{ padding: '3px 0' }}>
          <strong>{p.nombre}</strong> · {p.puesto} · {p.area}{p.sucursal ? ` · ${p.sucursal}` : ''}{p.jefe_id && porId[p.jefe_id] ? <span className="muted"> · reporta a {porId[p.jefe_id].nombre}</span> : ''}
          {p.email ? <span className="muted"> · {p.email}</span> : ''}</div>)}
          {!encontrados.length && <div className="muted small">Sin resultados.</div>}</div>}
      </div>
      {datos && <div className="card">{raices.map((p) => <Nodo key={p.id} p={p} hijos={hijos} abiertos={abiertos} alternar={alternar} nivel={0} />)}
        <div className="muted small" style={{ marginTop: 10 }}>{datos.length} personas activas.</div></div>}
    </div>
  )
}
