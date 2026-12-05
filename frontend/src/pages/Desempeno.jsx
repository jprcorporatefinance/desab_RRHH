import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, hoy, periodoActual, pesos } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

const SEM = { rojo: 'rechazada', amarillo: 'pendiente', verde: 'ok' }

export default function Desempeno({ usuario }) {
  const dir = ['direccion', 'admin'].includes(usuario.rol)
  const jefe = ['jefe', 'gerente', 'rrhh', 'admin'].includes(usuario.rol)
  const [tab, setTab] = useState(dir ? 'informe' : 'equipo')
  const [periodo, setPeriodo] = useState(periodoActual())
  const tabs = [...(dir ? [['informe', 'Informe mensual'], ['valor', 'Aporte de valor']] : []), ...(jefe ? [['equipo', 'Objetivos del equipo'], ['nuevo', 'Definir objetivos'], ['hito', 'Registrar logro']] : [])]
  return (
    <div>
      <Encabezado titulo="Desempeño" sub="Objetivos mensuales y puntuales, logros, controles y aporte de valor">
        <input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} style={{ width: 170 }} />
      </Encabezado>
      <Tabs actual={tab} onChange={setTab} tabs={tabs} />
      {tab === 'informe' && <Informe periodo={periodo} />}
      {tab === 'valor' && <Valor periodo={periodo} />}
      {tab === 'equipo' && <Equipo periodo={periodo} />}
      {tab === 'nuevo' && <NuevoObjetivo periodo={periodo} />}
      {tab === 'hito' && <NuevoHito />}
    </div>
  )
}

function Informe({ periodo }) {
  const { datos, error } = useCarga(`/api/desempeno/informe-mensual?periodo=${periodo}`)
  const [abierto, setAbierto] = useState(null)
  const [msg, setMsg] = useState(null)
  if (!datos) return <Cargando datos={datos} error={error} />
  return <>
    <div className="grid g3">{[['Requieren atención', datos.resumen.rojo, 'bad'], ['A seguir', datos.resumen.amarillo, 'warn'], ['En orden', datos.resumen.verde, 'good']].map(([t, v, c]) =>
      <div key={t} className="card kpi"><div className="v" style={{ color: `var(--${c})` }}>{v}</div><div className="l">{t}</div></div>)}</div>
    <div className="card"><div className="row" style={{ marginBottom: 10 }}><h2 style={{ margin: 0 }}>Personas ({datos.periodo})</h2><span className="spacer" />
      <Accion onClick={async () => setMsg((await api.post(`/api/desempeno/informe-mensual/enviar?periodo=${periodo}`)).enviado_a.join(', '))}>Enviar por mail a la Dirección</Accion></div>
      {msg && <div className="alert good">Enviado a {msg}</div>}
      <Tabla filas={datos.personas} onFila={(p) => setAbierto(abierto === p.empleado_id ? null : p.empleado_id)} cols={[
        { t: '', r: (p) => <Pill v={SEM[p.semaforo]} /> }, { t: 'Persona', k: 'nombre', r: (p) => <Link to={`/personas/${p.empleado_id}`}>{p.nombre}</Link> },
        { t: 'Puesto', k: 'puesto' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Objetivos', r: (p) => p.objetivos.cumplimiento_ponderado_pct != null ? `${p.objetivos.cumplimiento_ponderado_pct}%` : '—', n: true },
        { t: 'Horas', r: (p) => p.asistencia.horas, n: true }, { t: 'Ausencias', r: (p) => p.asistencia.ausencias, n: true },
        { t: 'Ventas', r: (p) => p.comercial?.ventas != null ? pesos(p.comercial.ventas) : '', n: true }, { t: 'Índice', k: 'indice', n: true },
        { t: 'Observaciones', r: (p) => p.observaciones.join(' · ') }]} />
      {abierto && (() => { const p = datos.personas.find((x) => x.empleado_id === abierto); return <div className="card" style={{ marginTop: 12 }}>
        <h3>{p.nombre}</h3>
        <Tabla filas={p.objetivos.objetivos} cols={[{ t: 'Objetivo', k: 'titulo' }, { t: 'Meta', r: (o) => `${o.meta} ${o.unidad}` }, { t: 'Logrado', r: (o) => o.valor ?? 'sin informar' },
          { t: 'Cumplimiento', r: (o) => o.cumplimiento_pct != null ? `${o.cumplimiento_pct}%` : '—', n: true }, { t: 'Validado', r: (o) => o.validado ? 'sí' : 'no' }]} vacio="Sin objetivos" />
        {p.comercial && !p.comercial.error && <div className="grid g4" style={{ marginTop: 12 }}>
          {[['Ventas', pesos(p.comercial.ventas)], ['Margen', `${pesos(p.comercial.margen)} (${p.comercial.margen_pct ?? '—'}%)`], ['Clientes activos', p.comercial.clientes_activos],
            ['Nuevos', p.comercial.clientes_nuevos], ['Retenidos', `${p.comercial.clientes_retenidos} (${p.comercial.retencion_pct ?? '—'}%)`], ['Perdidos (trimestre)', p.comercial.clientes_perdidos],
            ['Cartera 12 meses', p.comercial.cartera_12m], ['Comprobantes', p.comercial.comprobantes]].map(([t, v]) =>
            <div key={t} className="card kpi"><div className="v" style={{ fontSize: 18 }}>{v}</div><div className="l">{t}</div></div>)}</div>}
        {p.controles.length > 0 && <><h3>Controles cruzados</h3><Tabla filas={p.controles} cols={[{ t: 'Gravedad', k: 'gravedad', r: (a) => <Pill v={a.gravedad} /> }, { t: 'Fecha', k: 'fecha' }, { t: 'Control', k: 'control' }]} /></>}
      </div> })()}
    </div></>
}

function Valor({ periodo }) {
  const { datos, error } = useCarga(`/api/desempeno/aporte-de-valor?periodo=${periodo}`)
  if (!datos) return <Cargando datos={datos} error={error} />
  return <div className="card"><p className="muted">Índice 0–150 = objetivos 50% + asistencia 15% + productividad (operaciones por hora frente a la mediana del puesto) 20% + logros 15%. Sólo lo ve la Dirección.</p>
    <Tabla filas={datos} cols={[{ t: 'Persona', k: 'nombre' }, { t: 'Puesto', k: 'puesto' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Objetivos %', k: 'objetivos_pct', n: true },
      { t: 'Asistencia %', k: 'asistencia_pct', n: true }, { t: 'Productividad %', k: 'productividad_pct', n: true }, { t: 'Logros', k: 'hitos', n: true },
      { t: 'Índice', r: (f) => <b>{f.indice ?? '—'}</b>, n: true }, { t: 'Costo laboral', k: 'costo_laboral', r: (f) => pesos(f.costo_laboral), n: true },
      { t: 'Índice / $M costo', k: 'indice_por_millon_de_costo', n: true }]} /></div>
}

function Equipo({ periodo }) {
  const { datos, error } = useCarga(`/api/desempeno/equipo?periodo=${periodo}`)
  const [sel, setSel] = useState(null)
  const { datos: det, recargar } = useCarga(sel ? `/api/desempeno/objetivos?periodo=${periodo}&empleado_id=${sel}` : null)
  const [val, setVal] = useState({})
  return <>
    <div className="card"><Cargando datos={datos} error={error} />
      <Tabla filas={datos} onFila={(f) => setSel(f.empleado_id)} cols={[{ t: 'Persona', k: 'nombre' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Objetivos', k: 'objetivos', n: true },
        { t: 'Sin informar', k: 'sin_informar', n: true }, { t: 'Cumplimiento', r: (f) => f.cumplimiento_pct != null ? `${f.cumplimiento_pct}%` : '—', n: true }]} vacio="Sin personas a cargo" /></div>
    {det && <div className="card"><h2>Objetivos de {datos.find((d) => d.empleado_id === sel)?.nombre}</h2>
      <Tabla filas={det.objetivos} cols={[{ t: 'Objetivo', k: 'titulo' }, { t: 'Tipo', k: 'tipo' }, { t: 'Meta', r: (o) => `${o.meta} ${o.unidad}` }, { t: 'Fuente', k: 'fuente' },
        { t: 'Logrado', r: (o) => o.valor ?? '—' }, { t: '%', k: 'cumplimiento_pct', n: true },
        { t: '', r: (o) => o.fuente === 'manual' ? <div className="row"><input style={{ width: 110 }} type="number" value={val[o.id] ?? o.valor ?? ''} onChange={(e) => setVal({ ...val, [o.id]: e.target.value })} />
          <Accion onClick={async () => { await api.post(`/api/desempeno/objetivos/${o.id}/avance`, { periodo, valor: val[o.id] ?? o.valor }); recargar() }}>{o.valor != null && !o.validado ? 'Validar' : 'Guardar'}</Accion>
          <Accion className="btn danger" confirmar="¿Dar de baja el objetivo?" onClick={async () => { await api.post(`/api/desempeno/objetivos/${o.id}/baja`); recargar() }}>Baja</Accion></div> : <Pill v="automático" /> }]} /></div>}
  </>
}

function NuevoObjetivo({ periodo }) {
  const { datos: emps } = useCarga('/api/empleados')
  const [sel, setSel] = useState([])
  const [f, setF] = useState({ titulo: '', descripcion: '', tipo: 'RECURRENTE', indicador: '', meta: '', unidad: '', mayor_es_mejor: true, peso: 1, fuente: 'manual', desde: `${periodo}-01`, hasta: '' })
  const [ok, setOk] = useState(null)
  const IND = { manual: [], asistencia: ['presentismo', 'puntualidad', 'horas'], clarion: ['ventas', 'margen', 'margen_pct', 'clientes_nuevos', 'clientes_retenidos', 'clientes_perdidos', 'retencion_pct', 'comprobantes'] }
  return <div className="card"><h2>Definir objetivos</h2>
    <p className="muted">Mensuales (se miden todos los meses) o puntuales (un logro con fecha límite). Con fuente "asistencia" o "Clarion" se miden solos.</p>
    <div className="grid g3">
      <label>Título<input value={f.titulo} onChange={(e) => setF({ ...f, titulo: e.target.value })} /></label>
      <label>Tipo<select value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}><option value="RECURRENTE">Mensual recurrente</option><option value="PUNTUAL">Puntual (nuevo logro)</option></select></label>
      <label>Fuente<select value={f.fuente} onChange={(e) => setF({ ...f, fuente: e.target.value, indicador: IND[e.target.value][0] || '' })}><option value="manual">Manual (lo informa la persona)</option><option value="asistencia">Asistencia</option><option value="clarion">Clarion (vendedores)</option></select></label>
      <label>Indicador{IND[f.fuente].length ? <select value={f.indicador} onChange={(e) => setF({ ...f, indicador: e.target.value })}>{IND[f.fuente].map((i) => <option key={i}>{i}</option>)}</select>
        : <input value={f.indicador} onChange={(e) => setF({ ...f, indicador: e.target.value })} placeholder="ej. pedidos preparados" />}</label>
      <label>Meta<input type="number" value={f.meta} onChange={(e) => setF({ ...f, meta: e.target.value })} /></label>
      <label>Unidad<input value={f.unidad} onChange={(e) => setF({ ...f, unidad: e.target.value })} placeholder="%, $, clientes…" /></label>
      <label>Peso<input type="number" value={f.peso} onChange={(e) => setF({ ...f, peso: e.target.value })} /></label>
      <label>Desde<input type="date" value={f.desde} onChange={(e) => setF({ ...f, desde: e.target.value })} /></label>
      <label>Hasta (puntual)<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} /></label>
      <label><input type="checkbox" style={{ width: 'auto' }} checked={f.mayor_es_mejor} onChange={(e) => setF({ ...f, mayor_es_mejor: e.target.checked })} /> Más es mejor</label>
    </div>
    <label>Descripción<textarea value={f.descripcion} onChange={(e) => setF({ ...f, descripcion: e.target.value })} /></label>
    <h3>Para</h3>
    <div className="grid g3" style={{ maxHeight: 220, overflow: 'auto' }}>{(emps || []).map((e) => <label key={e.id}><input type="checkbox" style={{ width: 'auto' }} checked={sel.includes(e.id)}
      onChange={(ev) => setSel(ev.target.checked ? [...sel, e.id] : sel.filter((x) => x !== e.id))} /> {e.nombre_completo} <span className="muted">· {e.sucursal}</span></label>)}</div>
    {ok && <div className="alert good">{ok}</div>}
    <Accion className="btn primary" disabled={!sel.length || !f.titulo || !f.meta} onClick={async () => {
      const r = await api.post('/api/desempeno/objetivos', { ...f, empleado_ids: sel, hasta: f.hasta || null }); setOk(`${r.ids.length} objetivo(s) creados`)
    }}>Crear objetivos</Accion></div>
}

function NuevoHito() {
  const { datos: emps } = useCarga('/api/empleados')
  const [f, setF] = useState({ empleado_id: '', fecha: hoy(), titulo: '', descripcion: '', impacto: 2 })
  const [ok, setOk] = useState(false)
  return <div className="card"><h2>Registrar un logro</h2><div className="grid g4">
    <label>Persona<select value={f.empleado_id} onChange={(e) => setF({ ...f, empleado_id: Number(e.target.value) })}><option value="">—</option>{(emps || []).map((e) => <option key={e.id} value={e.id}>{e.nombre_completo}</option>)}</select></label>
    <label>Fecha<input type="date" value={f.fecha} onChange={(e) => setF({ ...f, fecha: e.target.value })} /></label>
    <label>Logro<input value={f.titulo} onChange={(e) => setF({ ...f, titulo: e.target.value })} /></label>
    <label>Impacto<select value={f.impacto} onChange={(e) => setF({ ...f, impacto: Number(e.target.value) })}><option value={1}>Bajo</option><option value={2}>Medio</option><option value={3}>Alto</option></select></label></div>
    <label>Descripción<textarea value={f.descripcion} onChange={(e) => setF({ ...f, descripcion: e.target.value })} /></label>
    {ok && <div className="alert good">Registrado</div>}
    <Accion className="btn primary" onClick={async () => { await api.post('/api/desempeno/hitos', f); setOk(true) }}>Registrar</Accion></div>
}
