import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'

export function useCarga(ruta, deps = []) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState(null)
  const recargar = useCallback(() => {
    if (!ruta) return
    setError(null)
    api.get(ruta).then(setDatos).catch((e) => setError(e.message))
  }, [ruta])
  useEffect(() => { recargar() }, [recargar, ...deps])
  return { datos, error, recargar, setDatos }
}

export function Encabezado({ titulo, sub, children }) {
  return (
    <div className="top">
      <div><h1>{titulo}</h1>{sub && <div className="muted">{sub}</div>}</div>
      <div className="row">{children}</div>
    </div>
  )
}

export function Error({ msg }) { return msg ? <div className="alert bad">{msg}</div> : null }
export function Cargando({ datos, error }) {
  if (error) return <Error msg={error} />
  if (datos == null) return <div className="muted">Cargando…</div>
  return null
}

const COLORES = {
  ok: 'good', aprobada: 'good', validado: 'good', FIRMADO: 'good', trabajando: 'good', conciliado: 'good', registrada: 'good',
  CERRADA: 'good', FIRMADA_DIRECCION: 'good', aplicada: 'good',
  pendiente: 'warn', revisar: 'warn', incompleta: 'warn', sin_fichar: 'warn', CALCULADA: 'warn', propuesta: 'warn',
  APROBADA_GERENCIAS: 'warn', APROBADA_RRHH: 'warn', enviado: 'warn', con_diferencias: 'bad',
  rechazada: 'bad', rechazado: 'bad', ausente: 'bad', anulada: 'gray', DISCONFORME: 'bad', alta: 'bad', media: 'warn', baja: 'gray',
  licencia: 'gray', franco: 'gray', feriado: 'gray', se_retiro: 'gray', BORRADOR: 'gray',
}
const TEXTOS = { sin_fichar: 'sin fichar', se_retiro: 'se retiró', APROBADA_GERENCIAS: 'aprobada gerencias',
  APROBADA_RRHH: 'aprobada RRHH', FIRMADA_DIRECCION: 'firmada Dirección', con_diferencias: 'con diferencias' }
export function Pill({ v }) { return v ? <span className={`pill ${COLORES[v] || ''}`}>{TEXTOS[v] || v}</span> : null }

export function Tabs({ tabs, actual, onChange }) {
  return <div className="tabs">{tabs.map(([k, t]) => <button key={k} className={actual === k ? 'on' : ''} onClick={() => onChange(k)}>{t}</button>)}</div>
}

export function Accion({ children, onClick, className = 'btn', confirmar, ...resto }) {
  const [ocupado, setOcupado] = useState(false)
  const [msg, setMsg] = useState(null)
  const correr = async () => {
    if (confirmar && !window.confirm(confirmar)) return
    setOcupado(true); setMsg(null)
    try { await onClick() } catch (e) { setMsg(e.message) } finally { setOcupado(false) }
  }
  return (
    <span>
      <button className={className} disabled={ocupado} onClick={correr} {...resto}>{ocupado ? 'Procesando…' : children}</button>
      {msg && <div className="alert bad small" style={{ marginTop: 6 }}>{msg}</div>}
    </span>
  )
}

export function Campo({ label, ...p }) { return <label>{label}<input {...p} /></label> }
export function Selector({ label, opciones, ...p }) {
  return <label>{label}<select {...p}>{opciones.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
}

export function Formulario({ inicial, campos, onGuardar, textoBoton = 'Guardar' }) {
  const [v, setV] = useState(inicial)
  const [msg, setMsg] = useState(null)
  useEffect(() => setV(inicial), [JSON.stringify(inicial)])
  const set = (k, x) => setV((a) => ({ ...a, [k]: x }))
  return (
    <form onSubmit={async (e) => { e.preventDefault(); setMsg(null); try { await onGuardar(v); setMsg({ ok: 'Guardado' }) } catch (er) { setMsg({ err: er.message }) } }}>
      <div className="grid g3">
        {campos.map((c) => {
          const valor = v?.[c.k] ?? ''
          if (c.opciones) return <Selector key={c.k} label={c.t} value={valor} opciones={c.opciones} onChange={(e) => set(c.k, e.target.value === '' ? null : (c.num ? Number(e.target.value) : e.target.value))} />
          if (c.tipo === 'checkbox') return <label key={c.k}><input type="checkbox" style={{ width: 'auto' }} checked={!!valor} onChange={(e) => set(c.k, e.target.checked)} /> {c.t}</label>
          if (c.tipo === 'textarea') return <label key={c.k} style={{ gridColumn: '1 / -1' }}>{c.t}<textarea value={valor} onChange={(e) => set(c.k, e.target.value)} /></label>
          return <Campo key={c.k} label={c.t} type={c.tipo || 'text'} value={valor} onChange={(e) => set(c.k, e.target.value === '' ? null : (c.num ? Number(e.target.value) : e.target.value))} />
        })}
      </div>
      <div className="row"><button className="btn primary">{textoBoton}</button>
        {msg?.ok && <span className="pill good">{msg.ok}</span>}{msg?.err && <span className="pill bad">{msg.err}</span>}</div>
    </form>
  )
}

// ---------------------------------------------------------------- tabla con filtros, orden y exportación
// Cada columna se filtra por su valor: `k` (campo de la fila) o `v` (función que devuelve el valor).
// El tipo de filtro se elige solo: rango para números, desde/hasta para fechas, lista para pocos valores
// (sucursal, estado, puesto, negocio, tipo...), texto para el resto. La búsqueda general mira toda la fila.
const esFecha = (x) => typeof x === 'string' && /^\d{4}-\d{2}(-\d{2})?([T ].*)?$/.test(x)
const esNum = (x) => x !== '' && x !== null && x !== undefined && typeof x !== 'boolean' && !isNaN(Number(x)) && !esFecha(x)
const texto = (x) => (x === null || x === undefined ? '' : typeof x === 'object' ? JSON.stringify(x) : String(x))
const sinAcentos = (t) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase()

// Valor de una celda para filtrar y ordenar: campo `k`, función `v`, o el texto de lo que se muestra.
function textoNodo(n) {
  if (n === null || n === undefined || typeof n === 'boolean') return ''
  if (typeof n === 'string' || typeof n === 'number') return n
  if (Array.isArray(n)) return n.map(textoNodo).join('')
  if (n.props) {
    if (n.type === 'input' || n.type === 'select' || n.type === 'button') return ''
    if (n.props.v !== undefined && typeof n.props.v === 'string') return n.props.v
    return textoNodo(n.props.children)
  }
  return ''
}
function valor(c, f) {
  if (c.v) return c.v(f)
  if (c.k) return f[c.k]
  if (c.r) { try { return textoNodo(c.r(f)) } catch { return undefined } }
  return undefined
}

function tipoColumna(c, filas) {
  const vals = filas.map((f) => valor(c, f)).filter((x) => x !== null && x !== undefined && x !== '')
  if (!vals.length) return null
  if (vals.every(esFecha)) return 'fecha'
  const distintos = new Set(vals.map(texto))
  if (vals.every(esNum) && distintos.size > 12) return 'numero'
  if (distintos.size <= 30) return 'lista'
  return 'texto'
}

function pasa(c, tipo, f, fil) {
  if (!fil) return true
  const x = valor(c, f)
  if (tipo === 'numero') {
    const n = Number(x)
    return (fil.min === '' || fil.min === undefined || n >= Number(fil.min)) && (fil.max === '' || fil.max === undefined || n <= Number(fil.max))
  }
  if (tipo === 'fecha') {
    const d = texto(x).slice(0, 10)
    return (!fil.desde || d >= fil.desde) && (!fil.hasta || d <= fil.hasta)
  }
  if (tipo === 'lista') return !fil.valores?.length || fil.valores.includes(texto(x))
  return !fil.q || sinAcentos(texto(x)).includes(sinAcentos(fil.q))
}

function FiltroColumna({ c, tipo, filas, fil, set }) {
  if (!tipo) return null
  if (tipo === 'numero') return <div className="row" style={{ flexWrap: 'nowrap' }}>
    <input placeholder="mín" value={fil?.min ?? ''} onChange={(e) => set({ ...fil, min: e.target.value })} style={{ minWidth: 60, padding: '4px 6px' }} />
    <input placeholder="máx" value={fil?.max ?? ''} onChange={(e) => set({ ...fil, max: e.target.value })} style={{ minWidth: 60, padding: '4px 6px' }} /></div>
  if (tipo === 'fecha') return <div style={{ display: 'grid', gap: 4 }}>
    <input type="date" value={fil?.desde ?? ''} onChange={(e) => set({ ...fil, desde: e.target.value })} style={{ padding: '4px 6px' }} />
    <input type="date" value={fil?.hasta ?? ''} onChange={(e) => set({ ...fil, hasta: e.target.value })} style={{ padding: '4px 6px' }} /></div>
  if (tipo === 'lista') {
    const opciones = [...new Set(filas.map((f) => texto(valor(c, f))))].sort((a, b) => a.localeCompare(b, 'es', { numeric: true }))
    return <select multiple size={Math.min(5, opciones.length)} value={fil?.valores || []} style={{ padding: 2, fontSize: 12, minWidth: 90 }}
      onChange={(e) => set({ valores: [...e.target.selectedOptions].map((o) => o.value) })}>
      {opciones.map((o) => <option key={o} value={o}>{o || '(vacío)'}</option>)}</select>
  }
  return <input placeholder="contiene…" value={fil?.q ?? ''} onChange={(e) => set({ q: e.target.value })} style={{ padding: '4px 6px', minWidth: 80 }} />
}

export function Tabla({ filas, cols, vacio = 'Sin datos', onFila, nombre = 'datos', sinFiltros }) {
  const [q, setQ] = useState('')
  const [abierto, setAbierto] = useState(false)
  const [filtros, setFiltros] = useState({})
  const [orden, setOrden] = useState(null)
  if (!filas) return null
  if (!filas.length) return <div className="muted">{vacio}</div>
  const tipos = Object.fromEntries(cols.map((c) => [c.t, tipoColumna(c, filas)]))
  let vista = filas.filter((f) => (!q || sinAcentos(texto(f)).includes(sinAcentos(q))) && cols.every((c) => pasa(c, tipos[c.t], f, filtros[c.t])))
  if (orden) {
    const c = cols.find((x) => x.t === orden.t)
    vista = [...vista].sort((a, b) => {
      const x = valor(c, a), y = valor(c, b)
      const r = esNum(x) && esNum(y) ? Number(x) - Number(y) : texto(x).localeCompare(texto(y), 'es', { numeric: true })
      return orden.asc ? r : -r
    })
  }
  const activos = Object.values(filtros).filter((f) => f && Object.values(f).some((v) => (Array.isArray(v) ? v.length : v))).length + (q ? 1 : 0)
  const exportar = () => {
    const usables = cols.filter((c) => c.t)
    const esc = (x) => `"${texto(x).replaceAll('"', '""')}"`
    const csv = [usables.map((c) => esc(c.t)).join(';'), ...vista.map((f) => usables.map((c) => esc(valor(c, f))).join(';'))].join('\r\n')
    const url = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8' }))
    const a = document.createElement('a'); a.href = url; a.download = `${nombre}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000)
  }
  const ordenar = (c) => { if (!c.t) return; setOrden(orden?.t === c.t ? { t: c.t, asc: !orden.asc } : { t: c.t, asc: true }) }
  return (
    <div>
      {!sinFiltros && filas.length > 3 && <div className="row" style={{ marginBottom: 8 }}>
        <input placeholder="Buscar en todo…" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 260, padding: '6px 10px' }} />
        <button className={`btn small ${abierto ? 'primary' : ''}`} style={{ padding: '6px 10px' }} onClick={() => setAbierto(!abierto)}>Filtros{activos ? ` (${activos})` : ''}</button>
        {activos > 0 && <button className="btn" style={{ padding: '6px 10px' }} onClick={() => { setFiltros({}); setQ('') }}>Limpiar</button>}
        <span className="spacer" /><span className="small muted">{vista.length} de {filas.length}</span>
        <button className="btn" style={{ padding: '6px 10px' }} onClick={exportar}>Exportar</button></div>}
      <div className="tabla"><table>
        <thead>
          <tr>{cols.map((c) => <th key={c.t} className={c.n ? 'n' : ''} onClick={() => ordenar(c)} style={c.t ? { cursor: 'pointer', userSelect: 'none' } : undefined}>
            {c.t}{orden?.t === c.t ? (orden.asc ? ' ▲' : ' ▼') : ''}</th>)}</tr>
          {abierto && <tr>{cols.map((c) => <th key={c.t} style={{ textTransform: 'none', fontWeight: 400, verticalAlign: 'top' }}>
            <FiltroColumna c={c} tipo={tipos[c.t]} filas={filas} fil={filtros[c.t]} set={(v) => setFiltros({ ...filtros, [c.t]: v })} /></th>)}</tr>}
        </thead>
        <tbody>{vista.map((f, i) => (
          <tr key={f.id ?? i} onClick={onFila ? () => onFila(f) : undefined} style={onFila ? { cursor: 'pointer' } : undefined}>
            {cols.map((c) => <td key={c.t} className={c.n ? 'n' : ''}>{c.r ? c.r(f) : texto(f[c.k])}</td>)}
          </tr>))}</tbody>
      </table></div>
      {!vista.length && <div className="muted" style={{ padding: 8 }}>Ningún registro cumple los filtros.</div>}
    </div>
  )
}
