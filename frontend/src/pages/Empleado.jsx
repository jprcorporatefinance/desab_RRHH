import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, fecha, periodoActual, pesos } from '../api'
import { Accion, Cargando, Encabezado, Error, Pill, Selector, Tabla, useCarga } from '../components/ui'

export function MisNovedades() {
  const { datos: tipos } = useCarga('/api/novedades/tipos')
  const { datos, error, recargar } = useCarga('/api/novedades')
  const { datos: saldo } = useCarga('/api/novedades/vacaciones/saldo')
  const [f, setF] = useState({ tipo: 'LIC_VAC', fecha: '', fecha_hasta: '', cantidad: 0, detalle: '' })
  const [avisos, setAvisos] = useState([])
  const [cert, setCert] = useState({})
  const propios = (tipos || []).filter((t) => t.empleado_puede_cargar)
  const tipoSel = propios.find((t) => t.codigo === f.tipo)
  return (
    <div>
      <Encabezado titulo="Mis novedades" sub="Licencias, vacaciones, horas extra y certificados médicos" />
      {saldo && <div className="grid g4">
        {[['Vacaciones que corresponden', saldo.corresponden], ['Gozadas', saldo.gozados], ['Solicitadas', saldo.solicitados], ['Saldo', saldo.saldo]].map(([l, v]) =>
          <div key={l} className="card kpi"><div className="v">{Number(v)}</div><div className="l">{l} {saldo.anio}</div></div>)}
      </div>}
      <div className="card">
        <h2>Cargar novedad</h2>
        {avisos.map((a) => <div key={a} className="alert">{a}</div>)}
        <div className="grid g4">
          <Selector label="Tipo" value={f.tipo} opciones={propios.map((t) => [t.codigo, t.nombre])} onChange={(e) => setF({ ...f, tipo: e.target.value })} />
          <label>Desde<input type="date" value={f.fecha} onChange={(e) => setF({ ...f, fecha: e.target.value })} /></label>
          {tipoSel?.unidad === 'dias' && <label>Hasta<input type="date" value={f.fecha_hasta} onChange={(e) => setF({ ...f, fecha_hasta: e.target.value })} /></label>}
          {tipoSel?.unidad === 'horas' && <label>Horas<input type="number" step="0.5" value={f.cantidad} onChange={(e) => setF({ ...f, cantidad: e.target.value })} /></label>}
          <label>Detalle<input value={f.detalle} onChange={(e) => setF({ ...f, detalle: e.target.value })} /></label>
        </div>
        <Accion className="btn primary" onClick={async () => {
          const r = await api.post('/api/novedades', { ...f, fecha_hasta: f.fecha_hasta || null, cantidad: f.cantidad || 0 })
          setAvisos(r.advertencias || []); recargar()
        }}>Enviar a mi jefe</Accion>
      </div>
      <div className="card">
        <h2>Historial</h2>
        <Cargando datos={datos} error={error} />
        <Tabla filas={datos} cols={[
          { t: 'Tipo', k: 'tipo_nombre' }, { t: 'Desde', k: 'fecha', r: (n) => fecha(n.fecha) }, { t: 'Hasta', k: 'fecha_hasta', r: (n) => fecha(n.fecha_hasta) },
          { t: 'Cant.', k: 'cantidad', n: true }, { t: 'Estado', k: 'estado', r: (n) => <Pill v={n.estado} /> }, { t: 'Detalle', r: (n) => n.motivo_rechazo || n.detalle },
          { t: 'Certificado', r: (n) => n.tipo === 'LIC_ENF' ? (cert[n.id] ? <Pill v="pendiente" /> : (
            <label className="btn small" style={{ margin: 0 }}>Subir<input type="file" accept="application/pdf,image/*" capture="environment" style={{ display: 'none' }} onChange={async (e) => {
              const fd = new FormData(); fd.append('archivo', e.target.files[0]); fd.append('novedad_id', n.id)
              await api.subir('/api/novedades/certificados', fd); setCert({ ...cert, [n.id]: true })
            }} /></label>)) : '' },
        ]} />
      </div>
    </div>
  )
}

export function MisRecibos() {
  const { datos, error, recargar } = useCarga('/api/liquidaciones/recibos/mios')
  const [firmando, setFirmando] = useState(null)
  const [clave, setClave] = useState('')
  const [obs, setObs] = useState('')
  const [err, setErr] = useState(null)
  const firmar = async (conforme) => {
    try { await api.post(`/api/liquidaciones/recibos/${firmando}/conformidad`, { conforme, password: clave, observacion: obs }); setFirmando(null); setClave(''); recargar() }
    catch (e) { setErr(e.message) }
  }
  return (
    <div>
      <Encabezado titulo="Mis recibos" sub="Firmados por DESAB y aprobados por la Dirección. Su firma registra fecha, hora e IP." />
      <Cargando datos={datos} error={error} />
      {(datos || []).map((r) => (
        <div key={r.id} className="card">
          <div className="row"><h3 style={{ margin: 0 }}>{r.tipo === 'SAC' ? 'SAC ' : ''}{r.periodo}</h3><span className="spacer" />
            <b style={{ fontSize: 20 }}>{pesos(r.neto)}</b></div>
          <div className="row small muted" style={{ margin: '6px 0 10px' }}>Aprobado por {r.firma_directorio_por} · {r.conformidad ? <Pill v={r.conformidad} /> : 'pendiente de su firma'}</div>
          <div className="row">
            <Accion onClick={() => api.descargar(`/api/liquidaciones/recibos/${r.id}/pdf`)}>Ver PDF</Accion>
            {!r.conformidad && <button className="btn primary" onClick={() => { setFirmando(r.id); setErr(null) }}>Firmar</button>}
          </div>
          {firmando === r.id && (
            <div style={{ marginTop: 12 }}>
              <Error msg={err} />
              <label>Su clave (para firmar)<input type="password" value={clave} onChange={(e) => setClave(e.target.value)} /></label>
              <label>Observación (obligatoria si no está conforme)<input value={obs} onChange={(e) => setObs(e.target.value)} /></label>
              <div className="row"><button className="btn primary" onClick={() => firmar(true)}>Firmo conforme</button>
                <button className="btn danger" onClick={() => firmar(false)}>Firmo en disconformidad</button></div>
            </div>)}
        </div>))}
      {datos && !datos.length && <div className="card muted">Todavía no hay recibos firmados.</div>}
    </div>
  )
}

export function MisObjetivos() {
  const [periodo, setPeriodo] = useState(periodoActual())
  const { datos, error, recargar } = useCarga(`/api/desempeno/objetivos?periodo=${periodo}`)
  const [val, setVal] = useState({})
  return (
    <div>
      <Encabezado titulo="Mis objetivos" sub="Los define su jefe o gerente. Usted informa el avance y su jefe lo valida.">
        <input type="month" value={periodo} onChange={(e) => setPeriodo(e.target.value)} style={{ width: 170 }} />
      </Encabezado>
      <Cargando datos={datos} error={error} />
      {datos && <div className="card kpi"><div className="v">{datos.cumplimiento_ponderado_pct ?? '—'}%</div><div className="l">Cumplimiento ponderado del mes</div></div>}
      {(datos?.objetivos || []).map((o) => (
        <div key={o.id} className="card">
          <div className="row"><h3 style={{ margin: 0 }}>{o.titulo}</h3><Pill v={o.tipo === 'PUNTUAL' ? 'puntual' : 'mensual'} /><span className="spacer" />
            <b>{o.cumplimiento_pct != null ? `${o.cumplimiento_pct}%` : 'sin informar'}</b></div>
          <div className="small muted" style={{ margin: '6px 0' }}>Meta: {o.meta} {o.unidad} · Indicador: {o.indicador || '—'} · Fuente: {o.fuente}{o.hasta ? ` · vence ${fecha(o.hasta)}` : ''}</div>
          {o.fuente === 'manual' && !o.validado && <div className="row">
            <input type="number" placeholder="Valor logrado" style={{ width: 160 }} value={val[o.id] ?? o.valor ?? ''} onChange={(e) => setVal({ ...val, [o.id]: e.target.value })} />
            <Accion onClick={async () => { await api.post(`/api/desempeno/objetivos/${o.id}/avance`, { periodo, valor: val[o.id] }); recargar() }}>Informar</Accion></div>}
          {o.validado && <Pill v="validado" />}
        </div>))}
    </div>
  )
}

export function Verificar() {
  const { codigo } = useParams()
  const { datos, error } = useCarga(`/api/publico/verificar/${codigo}`)
  return (
    <div className="login"><div className="card">
      <h2>Verificación de recibo</h2>
      <Cargando datos={datos} error={error} />
      {datos && (datos.valido ? (
        <div><div className="alert good">Recibo auténtico emitido por {String(datos.empleador || "").replace(/\.$/, "")}.</div>
          <p>Legajo {datos.legajo} · {datos.tipo} {datos.periodo}<br />Aprobado: {datos.aprobado_por}<br />
            Conformidad del empleado: {datos.conformidad_empleado || 'pendiente'}</p>
          <p className="small muted">Huella SHA-256 del PDF: <code style={{ wordBreak: 'break-all' }}>{datos.sha256_pdf}</code></p></div>
      ) : <div className="alert bad">El código no corresponde a un recibo válido.</div>)}
    </div></div>
  )
}
