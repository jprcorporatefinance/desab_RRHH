import { useMemo, useState } from 'react'
import { api, fecha, fechaHora, hoy } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

const haceDias = (n) => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10)

export function Asistencia({ usuario }) {
  const [tab, setTab] = useState('jornadas')
  const [desde, setDesde] = useState(haceDias(7))
  const [hasta, setHasta] = useState(hoy())
  const { datos: jor, error } = useCarga(tab === 'jornadas' ? `/api/asistencia/jornadas?desde=${desde}&hasta=${hasta}` : null)
  const { datos: fich, recargar: recFich } = useCarga(tab === 'revisar' ? `/api/asistencia/fichadas?desde=${desde}&hasta=${hasta}&solo_revisar=true` : null)
  const { datos: ctrl } = useCarga(tab === 'cruzados' ? `/api/desempeno/controles-cruzados?desde=${desde}&hasta=${hasta}` : null)
  const [dia, setDia] = useState(haceDias(1))
  const [res, setRes] = useState(null)
  const esRrhh = ['rrhh', 'admin'].includes(usuario.rol)
  return (
    <div>
      <Encabezado titulo="Asistencia" sub="Horas calculadas de fichadas QR + GPS y de la conexión a la red de cada sucursal">
        <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} style={{ width: 160 }} />
        <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} style={{ width: 160 }} />
      </Encabezado>
      <Tabs actual={tab} onChange={setTab} tabs={[['jornadas', 'Jornadas'], ['revisar', 'Fichadas a revisar'], ['cruzados', 'Controles cruzados'], ...(esRrhh ? [['proceso', 'Procesar y red']] : [])]} />
      {tab === 'jornadas' && <div className="card"><Cargando datos={jor} error={error} />
        <Tabla filas={jor} cols={[{ t: 'Fecha', k: 'fecha', r: (j) => fecha(j.fecha) }, { t: 'Persona', k: 'empleado' }, { t: 'Sucursal', k: 'sucursal' },
          { t: 'Entrada', k: 'entrada' }, { t: 'Salida', k: 'salida' }, { t: 'Horas', k: 'horas', n: true }, { t: 'En red', k: 'horas_red', n: true },
          { t: 'Teóricas', k: 'teoricas', n: true }, { t: 'Tarde (min)', k: 'tardanza_min', n: true }, { t: 'Extra (min)', k: 'extra_min', n: true },
          { t: 'Estado', k: 'estado', r: (j) => <Pill v={j.estado} /> }, { t: 'Fuente', k: 'fuente' }, { t: 'Obs.', k: 'observacion' }]} vacio="Sin jornadas procesadas en el rango" /></div>}
      {tab === 'revisar' && <div className="card"><Tabla filas={fich} cols={[{ t: 'Hora', k: 'ts', r: (f) => fechaHora(f.ts) }, { t: 'Persona', k: 'empleado' },
        { t: 'Tipo', r: (f) => f.tipo === 'E' ? 'Entrada' : 'Salida' }, { t: 'Distancia', r: (f) => f.distancia_m != null ? `${f.distancia_m} m` : 'sin GPS' },
        { t: 'Motivo', k: 'observacion' }, { t: '', r: (f) => <div className="row">
          <Accion onClick={async () => { await api.post(`/api/asistencia/fichadas/${f.id}/revisar`, { estado: 'ok', observacion: 'validada' }); recFich() }}>Validar</Accion>
          <Accion className="btn danger" onClick={async () => { await api.post(`/api/asistencia/fichadas/${f.id}/revisar`, { estado: 'anulada', observacion: 'anulada' }); recFich() }}>Anular</Accion></div> }]}
        vacio="No hay fichadas a revisar" /></div>}
      {tab === 'cruzados' && <div className="card"><p className="muted">Compara fichadas, conexión a la red de la sucursal, actividad en Clarion y novedades.</p>
        <Tabla filas={ctrl} cols={[{ t: 'Gravedad', k: 'gravedad', r: (a) => <Pill v={a.gravedad} /> }, { t: 'Fecha', k: 'fecha', r: (a) => fecha(a.fecha) }, { t: 'Persona', k: 'nombre' },
          { t: 'Sucursal', k: 'sucursal' }, { t: 'Control', k: 'control' }]} vacio="Sin desvíos detectados" /></div>}
      {tab === 'proceso' && <Proceso dia={dia} setDia={setDia} res={res} setRes={setRes} />}
    </div>
  )
}

function Proceso({ dia, setDia, res, setRes }) {
  const { datos: ag, recargar } = useCarga('/api/asistencia/red/agentes')
  const { datos: suc } = useCarga('/api/sucursales')
  const [nuevo, setNuevo] = useState({ sucursal_id: '', nombre: '', redes_ip: '' })
  const [token, setToken] = useState(null)
  return (
    <>
      <div className="card"><h2>Procesar un día</h2><p className="muted">Se hace solo todas las noches. Úselo para reprocesar un día corregido.</p>
        <div className="row"><input type="date" value={dia} onChange={(e) => setDia(e.target.value)} style={{ width: 170 }} />
          <Accion className="btn primary" onClick={async () => setRes(await api.post(`/api/asistencia/procesar?fecha=${dia}`))}>Procesar</Accion></div>
        {res && <div className="alert good">Procesados {res.procesados} · ausencias {res.ausentes} · tardanzas {res.tardanzas} · extras {res.extras} · salidas por red {res.salidas_por_red}</div>}
      </div>
      <div className="card"><h2>Agentes de red por sucursal</h2>
        <p className="muted small">El agente corre en el router o un equipo de la sucursal y cada 5 minutos informa qué celulares registrados están conectados al Wi-Fi (ver ops/agente_red.py).</p>
        <Tabla filas={ag} cols={[{ t: 'Agente', k: 'nombre' }, { t: 'Sucursal', k: 'sucursal_id' }, { t: 'IP de la sucursal', k: 'redes_ip' },
          { t: 'Último contacto', k: 'ultimo_contacto', r: (a) => fechaHora(a.ultimo_contacto) }]} vacio="Sin agentes" />
        <div className="grid g4" style={{ marginTop: 12 }}>
          <label>Sucursal<select value={nuevo.sucursal_id} onChange={(e) => setNuevo({ ...nuevo, sucursal_id: e.target.value })}><option value="">—</option>{(suc || []).map((s) => <option key={s.id} value={s.id}>{s.nombre}</option>)}</select></label>
          <label>Nombre<input value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} /></label>
          <label>IP pública / rango (CIDR)<input value={nuevo.redes_ip} onChange={(e) => setNuevo({ ...nuevo, redes_ip: e.target.value })} /></label>
        </div>
        <Accion onClick={async () => { setToken((await api.post('/api/asistencia/red/agentes', { ...nuevo, sucursal_id: Number(nuevo.sucursal_id) })).token); recargar() }}>Crear agente</Accion>
        {token && <div className="alert good">Token del agente (se muestra una sola vez): <code style={{ wordBreak: 'break-all' }}>{token}</code></div>}
      </div>
    </>
  )
}

export function Aprobaciones({ usuario }) {
  const { datos, recargar } = useCarga('/api/novedades?estado=pendiente')
  const esRrhh = ['rrhh', 'admin'].includes(usuario.rol)
  const { datos: certs, recargar: recCert } = useCarga(esRrhh ? '/api/novedades/certificados?estado=pendiente' : null)
  const { datos: disp, recargar: recDisp } = useCarga(esRrhh ? '/api/dispositivos/pendientes' : null)
  const decidir = async (id, aprobar) => {
    const motivo = aprobar ? '' : window.prompt('Motivo del rechazo') || ''
    await api.post(`/api/novedades/${id}/decidir`, { aprobar, motivo }); recargar()
  }
  return (
    <div>
      <Encabezado titulo="Aprobaciones" sub="Novedades de su equipo: las generadas por el sistema (ausencias, tardanzas, extras) y las que cargan las personas" />
      <div className="card"><h2>Novedades pendientes</h2>
        <Tabla filas={datos} cols={[{ t: 'Persona', k: 'empleado' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Tipo', k: 'tipo_nombre' },
          { t: 'Fecha', r: (n) => `${fecha(n.fecha)}${n.fecha_hasta && n.fecha_hasta !== n.fecha ? ' → ' + fecha(n.fecha_hasta) : ''}` },
          { t: 'Cant.', r: (n) => `${n.cantidad} ${n.unidad}`, n: true }, { t: 'Origen', k: 'origen' }, { t: 'Detalle', k: 'detalle' },
          { t: '', r: (n) => <div className="row"><Accion className="btn primary" onClick={() => decidir(n.id, true)}>Aprobar</Accion>
            <Accion className="btn danger" onClick={() => decidir(n.id, false)}>Rechazar</Accion></div> }]} vacio="Nada pendiente" /></div>
      {esRrhh && <div className="card"><h2>Certificados médicos</h2>
        <p className="small muted">Datos de salud: sólo los ve RRHH. Cada apertura queda registrada.</p>
        <Tabla filas={certs} cols={[{ t: 'Persona', k: 'empleado' }, { t: 'Subido', k: 'subido', r: (c) => fechaHora(c.subido) }, { t: 'Archivo', k: 'nombre_archivo' },
          { t: '', r: (c) => <div className="row"><Accion onClick={() => api.descargar(`/api/novedades/certificados/${c.id}/archivo`)}>Ver</Accion>
            <Accion className="btn primary" onClick={async () => { await api.post(`/api/novedades/certificados/${c.id}/validar`, { aprobar: true }); recCert(); recargar() }}>Validar</Accion>
            <Accion className="btn danger" onClick={async () => { await api.post(`/api/novedades/certificados/${c.id}/validar`, { aprobar: false, motivo: window.prompt('Motivo') || 'rechazado' }); recCert() }}>Rechazar</Accion></div> }]}
          vacio="Sin certificados pendientes" /></div>}
      {esRrhh && <div className="card"><h2>Celulares nuevos</h2>
        <Tabla filas={disp} cols={[{ t: 'Persona', k: 'empleado' }, { t: 'Usuario', k: 'usuario' }, { t: 'Dispositivo', r: (d) => d.descripcion.slice(0, 60) },
          { t: '', r: (d) => <Accion onClick={async () => { await api.post(`/api/dispositivos/${d.id}/aprobar`); recDisp() }}>Aprobar</Accion> }]} vacio="Sin celulares por aprobar" /></div>}
    </div>
  )
}

const COLOR_LIC = { LIC_VAC: '#1f6b58', LIC_ENF: '#b3261e', LIC_ESP: '#5b6ea8' }

export function Vacaciones() {
  const anio = new Date().getFullYear()
  const [desde, setDesde] = useState(`${anio}-10-01`)
  const [hasta, setHasta] = useState(`${anio + 1}-04-30`)
  const { datos } = useCarga(`/api/novedades/vacaciones/gantt?desde=${desde}&hasta=${hasta}`)
  const { datos: control } = useCarga(`/api/novedades/vacaciones/control?anio=${anio}`)
  const [tab, setTab] = useState('gantt')
  const d0 = new Date(desde + 'T00:00:00'), d1 = new Date(hasta + 'T00:00:00')
  const total = (d1 - d0) / 864e5 + 1
  const filas = useMemo(() => {
    const m = {}
    ;(datos || []).forEach((x) => { (m[x.empleado_id] ||= { nombre: x.nombre, sucursal: x.sucursal, items: [] }).items.push(x) })
    return Object.values(m).sort((a, b) => (a.sucursal + a.nombre).localeCompare(b.sucursal + b.nombre))
  }, [datos])
  const pos = (f) => Math.max(0, (new Date(f + 'T00:00:00') - d0) / 864e5) / total * 100
  const meses = []
  for (let d = new Date(d0); d <= d1; d.setMonth(d.getMonth() + 1, 1)) meses.push(new Date(d))
  return (
    <div>
      <Encabezado titulo="Vacaciones y licencias" sub="Quién sale en cada época (período legal 1/10 al 30/4, LCT art. 154)">
        <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} style={{ width: 160 }} />
        <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} style={{ width: 160 }} />
      </Encabezado>
      <Tabs actual={tab} onChange={setTab} tabs={[['gantt', 'Diagrama'], ['control', `Control de días ${anio}`]]} />
      {tab === 'gantt' && <div className="card gantt">
        <div className="gantt-row" style={{ fontSize: 12, color: 'var(--muted)' }}><div>Persona</div><div className="gantt-bar-area">
          {meses.map((m) => <span key={m.toISOString()} style={{ position: 'absolute', left: `${pos(m.toISOString().slice(0, 10))}%`, top: 8 }}>{m.toLocaleDateString('es-AR', { month: 'short', year: '2-digit' })}</span>)}</div></div>
        {filas.map((f) => <div key={f.nombre} className="gantt-row"><div className="small"><b>{f.nombre}</b><br /><span className="muted">{f.sucursal}</span></div>
          <div className="gantt-bar-area">{f.items.map((x) => <div key={x.novedad_id} className="gantt-bar" title={`${x.tipo} ${x.desde} → ${x.hasta} (${x.estado})`}
            style={{ left: `${pos(x.desde)}%`, width: `${Math.max(.6, pos(x.hasta) - pos(x.desde) + 100 / total)}%`, background: COLOR_LIC[x.tipo], opacity: x.estado === 'pendiente' ? .5 : 1 }}>
            {x.tipo === 'LIC_VAC' ? 'Vac.' : x.tipo === 'LIC_ENF' ? 'Enf.' : 'Lic.'}</div>)}</div></div>)}
        {!filas.length && <div className="muted">Sin licencias en el rango</div>}
        <p className="small muted">Verde: vacaciones · Rojo: enfermedad · Azul: especiales · Transparente: pendiente de aprobación.</p>
      </div>}
      {tab === 'control' && <div className="card"><Tabla filas={control} cols={[{ t: 'Persona', k: 'nombre' }, { t: 'Sucursal', k: 'sucursal' },
        { t: 'Corresponden', k: 'corresponden', n: true }, { t: 'Gozados', r: (c) => Number(c.gozados), n: true }, { t: 'Solicitados', r: (c) => Number(c.solicitados), n: true },
        { t: 'Saldo', r: (c) => <b>{Number(c.saldo)}</b>, n: true }]} /></div>}
    </div>
  )
}
