import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import L from 'leaflet'
import { api, periodoActual, pesos } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

const COLOR = { trabajando: '#1e7a46', sin_fichar: '#b26b00', se_retiro: '#7b8580', licencia: '#5b6ea8', franco: '#a8b0ac', feriado: '#a8b0ac' }

function Mapa({ datos }) {
  const ref = useRef(), mapa = useRef()
  useEffect(() => {
    if (!mapa.current) {
      mapa.current = L.map(ref.current, { zoomControl: true }).setView([-34.3, -62.8], 7)
      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', { attribution: '© OpenStreetMap', maxZoom: 18 }).addTo(mapa.current)
    }
    const capa = L.layerGroup().addTo(mapa.current)
    datos.sucursales.filter((s) => s.lat).forEach((s) => {
      L.circleMarker([s.lat, s.lon], { radius: 8 + Math.min(14, s.total), color: '#14463a', weight: 2, fillColor: s.sin_fichar ? '#e8a33a' : '#3fa37a', fillOpacity: .55 })
        .bindPopup(`<b>${s.sucursal}</b><br>Trabajando: ${s.trabajando} · Sin fichar: ${s.sin_fichar} · Licencia: ${s.licencia}`).addTo(capa)
    })
    datos.personas.filter((p) => p.lat).forEach((p) => {
      L.circleMarker([p.lat, p.lon], { radius: 5, color: COLOR[p.estado] || '#333', weight: 2, fillOpacity: .9 })
        .bindPopup(`<b>${p.nombre}</b><br>${p.puesto}<br>${p.estado} · ${p.ultima_fichada || ''}${p.dentro_geocerca === false ? '<br><b>Fuera de la geocerca</b>' : ''}`).addTo(capa)
    })
    return () => capa.remove()
  }, [datos])
  return <div ref={ref} className="mapa" />
}

export default function Tablero({ usuario }) {
  const [tab, setTab] = useState('vivo')
  const { datos, error, recargar } = useCarga('/api/tablero/en-vivo')
  const { datos: alertas } = useCarga('/api/tablero/alertas')
  const [periodo, setPeriodo] = useState(periodoActual())
  const { datos: mes } = useCarga(tab === 'mes' ? `/api/tablero/mes?periodo=${periodo}` : null)
  const [filtro, setFiltro] = useState('')
  useEffect(() => { const t = setInterval(recargar, 60000); return () => clearInterval(t) }, [recargar])
  const r = datos?.resumen
  return (
    <div>
      <Encabezado titulo="Tablero" sub={datos ? `Hoy ${datos.fecha} · actualizado ${datos.hora}` : ''}>
        <Accion onClick={async () => recargar()}>Actualizar</Accion>
      </Encabezado>
      <Tabs actual={tab} onChange={setTab} tabs={[['vivo', 'Quién está trabajando'], ['mes', 'Mes por sucursal'], ['alertas', 'Alertas']]} />
      <Cargando datos={datos} error={error} />
      {tab === 'vivo' && datos && <>
        <div className="grid g4">
          {[['Trabajando ahora', r.trabajando, 'good'], ['Sin fichar', r.sin_fichar, 'warn'], ['Licencia', r.licencia], ['Fichadas a revisar', r.a_revisar, 'bad']].map(([l, v, c]) =>
            <div key={l} className="card kpi"><div className="v" style={{ color: c ? `var(--${c})` : undefined }}>{v}</div><div className="l">{l} de {r.total}</div></div>)}
        </div>
        <div className="card"><Mapa datos={datos} /></div>
        <div className="card">
          <div className="row" style={{ marginBottom: 10 }}><h2 style={{ margin: 0 }}>Personas</h2><span className="spacer" />
            <input placeholder="Buscar persona o sucursal" style={{ maxWidth: 260 }} value={filtro} onChange={(e) => setFiltro(e.target.value)} /></div>
          <Tabla filas={datos.personas.filter((p) => !filtro || (p.nombre + p.sucursal).toLowerCase().includes(filtro.toLowerCase()))} cols={[
            { t: 'Persona', k: 'nombre', r: (p) => <Link to={`/personas/${p.empleado_id}`}>{p.nombre}</Link> }, { t: 'Sucursal', k: 'sucursal' },
            { t: 'Estado', k: 'estado', r: (p) => <Pill v={p.estado} /> }, { t: 'Entrada', k: 'entrada' }, { t: 'Horario', k: 'horario' },
            { t: 'Ubicación', r: (p) => p.dentro_geocerca == null ? '—' : p.dentro_geocerca ? 'en sucursal' : <Pill v="revisar" /> },
            { t: 'Red', r: (p) => p.en_red ? 'conectado' : '—' },
          ]} />
        </div>
        <div className="card"><h2>Por sucursal</h2>
          <Tabla filas={datos.sucursales} cols={[{ t: 'Sucursal', k: 'sucursal' }, { t: 'Trabajando', k: 'trabajando', n: true },
            { t: 'Sin fichar', k: 'sin_fichar', n: true }, { t: 'Licencia', k: 'licencia', n: true }, { t: 'Se retiró', k: 'se_retiro', n: true },
            { t: 'A revisar', k: 'a_revisar', n: true }, { t: 'Total', k: 'total', n: true }]} /></div>
      </>}
      {tab === 'mes' && <div className="card">
        <div className="row" style={{ marginBottom: 10 }}><input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} style={{ width: 170 }} />
          {['rrhh', 'admin'].includes(usuario.rol) && <Accion onClick={() => api.post(`/api/integraciones/clarion/margen?periodo=${periodo}`)}>Traer margen bruto de Clarion</Accion>}</div>
        {mes && <Tabla filas={mes.sucursales} cols={[{ t: 'Sucursal', k: 'sucursal' }, { t: 'Horas', k: 'horas', n: true },
          { t: 'Teóricas', k: 'horas_teoricas', n: true }, { t: 'Extras', k: 'horas_extra', n: true }, { t: 'Ausentismo %', k: 'ausentismo_pct', n: true },
          { t: 'Costo laboral', k: 'costo_laboral', r: (s) => pesos(s.costo_laboral), n: true }, { t: 'Presupuesto', k: 'costo_ppto', r: (s) => pesos(s.costo_ppto), n: true },
          { t: 'Desvío', k: 'costo_desvio_pct', n: true, r: (s) => s.costo_desvio_pct == null ? '—' : <span style={{ color: s.costo_desvio_pct > 0 ? 'var(--bad)' : 'var(--good)', whiteSpace: 'nowrap' }}>{s.costo_desvio_pct > 0 ? '+' : ''}{s.costo_desvio_pct} %</span> },
          { t: 'Personas', n: true, r: (s) => s.personas == null && s.personas_ppto == null ? '—' : <>{s.personas ?? '—'}{s.personas_ppto != null && <span className="muted"> / {s.personas_ppto}</span>}</> }, { t: 'Margen bruto', k: 'margen_bruto', r: (s) => pesos(s.margen_bruto), n: true },
          { t: 'Costo / margen', n: true, r: (s) => s.costo_sobre_margen_pct == null ? '—' : <Pill v={s.costo_sobre_margen_pct > mes.objetivo_costo_sobre_margen_pct ? 'rechazada' : 'ok'} /> },
          { t: '%', k: 'costo_sobre_margen_pct', n: true }]} />}
        <p className="small muted">Objetivo de la Dirección: costo laboral ≤ 11% del margen bruto. Presupuesto y personas presupuestadas: <Link to="/presupuesto">Presupuesto de personal</Link> (personas con recibo / presupuestadas).</p>
      </div>}
      {tab === 'alertas' && alertas && <div className="card"><Tabla filas={Object.entries(alertas).map(([k, v]) => ({ k, v: Array.isArray(v) ? (v.join(', ') || 0) : v }))}
        cols={[{ t: 'Control', r: (a) => a.k.replaceAll('_', ' ') }, { t: 'Cantidad', k: 'v', n: true }]} /></div>}
    </div>
  )
}
