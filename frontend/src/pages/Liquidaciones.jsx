import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fechaHora, hoy, periodoActual, pesos } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

const PASOS = [['CALCULADA', 'Calculada'], ['APROBADA_GERENCIAS', 'Gerencias'], ['APROBADA_RRHH', 'RRHH / Adm.'], ['FIRMADA_DIRECCION', 'Dirección'], ['CERRADA', 'Cerrada']]
const ORDEN = { BORRADOR: 0, CALCULADA: 1, APROBADA_GERENCIAS: 2, APROBADA_RRHH: 3, FIRMADA_DIRECCION: 4, CERRADA: 5 }

export function Liquidaciones({ usuario }) {
  const { datos, error } = useCarga('/api/liquidaciones')
  const [f, setF] = useState({ periodo: periodoActual(), tipo: 'MENSUAL', fecha_pago: hoy() })
  const nav = useNavigate()
  return (
    <div>
      <Encabezado titulo="Liquidaciones" sub="Circuito: cálculo → gerencias → RRHH → Dirección → banco → conciliación → Clarion" />
      {['rrhh', 'admin'].includes(usuario.rol) && <div className="card"><h2>Nueva liquidación</h2><div className="grid g4">
        <label>Período<input type="month" value={f.periodo} onChange={(e) => setF({ ...f, periodo: e.target.value })} /></label>
        <label>Tipo<select value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}><option value="MENSUAL">Mensual</option><option value="SAC">SAC</option></select></label>
        <label>Fecha de pago<input type="date" value={f.fecha_pago} onChange={(e) => setF({ ...f, fecha_pago: e.target.value })} /></label></div>
        <Accion className="btn primary" onClick={async () => { const l = await api.post('/api/liquidaciones', f); nav(`/liquidaciones/${l.id}`) }}>Crear</Accion></div>}
      <Cargando datos={datos} error={error} />
      <div className="card"><Tabla filas={datos} onFila={(l) => nav(`/liquidaciones/${l.id}`)} cols={[{ t: 'Período', k: 'periodo' }, { t: 'Tipo', r: (l) => `${l.tipo} N° ${l.numero}` },
        { t: 'Estado', k: 'estado', r: (l) => <Pill v={l.estado} /> }, { t: 'Personas', k: 'personas', n: true }, { t: 'Remunerativo', k: 'remunerativo', r: (l) => pesos(l.remunerativo), n: true },
        { t: 'Neto', k: 'neto', r: (l) => pesos(l.neto), n: true }, { t: 'Contribuciones', k: 'contribuciones', r: (l) => pesos(l.contribuciones), n: true }, { t: 'Pago', k: 'pago_estado', r: (l) => <Pill v={l.pago_estado} /> }]} /></div>
    </div>
  )
}

export function LiquidacionDetalle({ usuario }) {
  const { id } = useParams()
  const { datos: l, error, recargar, setDatos } = useCarga(`/api/liquidaciones/${id}`)
  const { datos: recibos, recargar: recRec } = useCarga(`/api/liquidaciones/${id}/recibos`)
  const [tab, setTab] = useState('resumen')
  const [totp, setTotp] = useState('')
  const [abierto, setAbierto] = useState(null)
  const rol = usuario.rol
  if (!l) return <Cargando datos={l} error={error} />
  const n = ORDEN[l.estado]
  const avanzar = async (destino) => { setDatos(await api.post(`/api/liquidaciones/${id}/avanzar`, { destino, totp })); recRec() }
  const recalc = async () => { setDatos(await api.post(`/api/liquidaciones/${id}/calcular`)); recRec() }
  return (
    <div>
      <Encabezado titulo={`Liquidación ${l.tipo} ${l.periodo}`} sub={`N° ${l.numero} · pago ${l.fecha_pago || '—'} · banco ${l.banco}`}>
        <Link className="btn" to="/liquidaciones">Volver</Link>
      </Encabezado>
      <div className="firma-steps">{PASOS.map(([e, t]) => <div key={e} className={`s ${ORDEN[e] <= n ? 'ok' : ORDEN[e] === n + 1 ? 'now' : ''}`}>{t}</div>)}
        <div className={`s ${l.pago_estado === 'conciliado' ? 'ok' : ''}`}>Pago {l.pago_estado}</div></div>
      {l.advertencias.map((a) => <div key={a} className="alert">{a}</div>)}
      <div className="card"><div className="row">
        {['rrhh', 'admin'].includes(rol) && n <= 1 && <Accion className="btn primary" onClick={recalc}>{n === 0 ? 'Calcular' : 'Recalcular'}</Accion>}
        {['rrhh', 'admin', 'direccion'].includes(rol) && n >= 2 && n < 4 && usuario.totp_activo &&
          <input placeholder="Código 2FA" value={totp} onChange={(e) => setTotp(e.target.value)} style={{ width: 130 }} />}
        {['rrhh', 'admin'].includes(rol) && l.estado === 'APROBADA_GERENCIAS' && <Accion className="btn primary" onClick={() => avanzar('APROBADA_RRHH')}>Aprobar (RRHH / Administración)</Accion>}
        {['direccion', 'admin'].includes(rol) && l.estado === 'APROBADA_RRHH' && <Accion className="btn primary" confirmar="Firma la liquidación y emite los recibos firmados. ¿Confirma?" onClick={() => avanzar('FIRMADA_DIRECCION')}>Firmar por la Dirección</Accion>}
        {['rrhh', 'admin'].includes(rol) && l.estado === 'FIRMADA_DIRECCION' && <Accion onClick={() => avanzar('CERRADA')}>Cerrar liquidación</Accion>}
        <span className="spacer" />
        {n >= 3 && <Accion onClick={() => api.descargar(`/api/liquidaciones/${id}/exportar`, `liquidacion_${l.periodo}.zip`)}>Archivos ARCA / Clarion / sindicatos (ZIP)</Accion>}
        {n >= 4 && ['rrhh', 'admin'].includes(rol) && <Accion className="btn primary" onClick={async () => { await api.descargar(`/api/liquidaciones/${id}/archivo-banco`, `haberes_${l.periodo}_${l.banco}.txt`); recargar() }}>Archivo para el banco</Accion>}
      </div></div>
      <Tabs actual={tab} onChange={setTab} tabs={[['resumen', 'Resumen y gerencias'], ['recibos', 'Recibos'], ['asiento', 'Asiento contable'], ['pago', 'Pago y conciliación'], ['pasos', 'Procedimiento']]} />
      {tab === 'resumen' && <>
        <div className="grid g4">{[['Remunerativo', l.remunerativo], ['No remunerativo', l.no_remunerativo], ['Neto a pagar', l.neto], ['Contribuciones', l.contribuciones]].map(([t, v]) =>
          <div key={t} className="card kpi"><div className="v">{pesos(v)}</div><div className="l">{t} · {l.personas} personas</div></div>)}</div>
        <div className="card"><h2>Por sucursal</h2>
          <Tabla filas={l.por_sucursal} cols={[{ t: 'Sucursal', k: 'sucursal' }, { t: 'Personas', k: 'personas', n: true }, { t: 'Neto', k: 'neto', r: (s) => pesos(s.neto), n: true },
            { t: 'Costo total', k: 'costo_total', r: (s) => pesos(s.costo_total), n: true },
            { t: 'Gerencia', r: (s) => l.estado !== 'CALCULADA' ? <Pill v="aprobada" /> : l.sucursales_pendientes.includes(s.sucursal_id) ?
              (['gerente', 'admin'].includes(rol) ?
                <div className="row"><Accion className="btn primary" onClick={async () => setDatos(await api.post(`/api/liquidaciones/${id}/gerencia`, { sucursal_id: s.sucursal_id }))}>Aprobar</Accion>
                  <Accion className="btn danger" onClick={async () => setDatos(await api.post(`/api/liquidaciones/${id}/gerencia`, { sucursal_id: s.sucursal_id, aprobar: false, comentario: window.prompt('Observación') || '' }))}>Observar</Accion></div>
                : <Pill v="pendiente" />) : <Pill v="aprobada" /> }]} /></div>
        <div className="card"><h2>Firmas y controles</h2>
          <Tabla filas={l.aprobaciones} cols={[{ t: 'Nivel', k: 'nivel' }, { t: 'Sucursal', k: 'sucursal_id' }, { t: 'Usuario', k: 'usuario' },
            { t: 'Decisión', k: 'decision', r: (a) => <Pill v={a.decision} /> }, { t: 'Neto controlado', k: 'total_neto', r: (a) => pesos(a.total_neto), n: true }, { t: 'Comentario', k: 'comentario' },
            { t: 'Fecha', k: 'ts', r: (a) => fechaHora(a.ts) }]} vacio="Sin firmas todavía" /></div>
      </>}
      {tab === 'recibos' && <div className="card"><Tabla filas={recibos} onFila={(r) => setAbierto(abierto === r.id ? null : r.id)} cols={[
        { t: 'Legajo', k: 'legajo' }, { t: 'Persona', k: 'nombre' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Remunerativo', k: 'remunerativo', r: (r) => pesos(r.remunerativo), n: true },
        { t: 'Descuentos', k: 'descuentos', r: (r) => pesos(r.descuentos), n: true }, { t: 'Neto', k: 'neto', r: (r) => <b>{pesos(r.neto)}</b>, n: true }, { t: 'Firma', r: (r) => <Pill v={r.conformidad || (r.pdf ? 'pendiente' : '')} /> },
        { t: '', r: (r) => <Accion onClick={() => api.descargar(`/api/liquidaciones/recibos/${r.id}/pdf`)}>PDF</Accion> }]} />
        {abierto && (() => { const r = recibos.find((x) => x.id === abierto); return <div className="card" style={{ marginTop: 12 }}><h3>{r.nombre}</h3>
          <Tabla filas={r.lineas} cols={[{ t: 'Cód.', k: 'codigo' }, { t: 'Concepto', k: 'descripcion' }, { t: 'Cant.', r: (x) => `${x.cantidad} ${x.unidad}` },
            { t: 'Tipo', k: 'tipo' }, { t: 'Importe', k: 'importe', r: (x) => pesos(x.importe), n: true }, { t: 'Base legal', k: 'fuente' }]} /></div> })()}
      </div>}
      {tab === 'asiento' && <Asiento id={id} />}
      {tab === 'pago' && <Pago l={l} id={id} rol={rol} recargar={recargar} />}
      {tab === 'pasos' && <Checklist clave={l.tipo === 'SAC' ? 'sac' : 'mensual'} refId={id} />}
    </div>
  )
}

function Asiento({ id }) {
  const { datos, error } = useCarga(`/api/liquidaciones/${id}/asiento`)
  if (!datos) return <Cargando datos={datos} error={error} />
  return <div className="card"><h2>Asiento de sueldos para Clarion</h2>
    {datos.avisos.map((a) => <div key={a} className="alert">{a}</div>)}
    <Tabla filas={datos.lineas} cols={[{ t: 'Cuenta', k: 'cuenta' }, { t: 'Detalle', k: 'detalle' }, { t: 'Debe', r: (l) => Number(l.debe) ? pesos(l.debe) : '', n: true },
      { t: 'Haber', r: (l) => Number(l.haber) ? pesos(l.haber) : '', n: true }]} />
    <p style={{ textAlign: 'right' }}><b>Debe {pesos(datos.total_debe)} · Haber {pesos(datos.total_haber)}</b></p>
    <p className="small muted">Al firmar la Dirección se genera la propuesta para Clarion; pasa a registración cuando la aprueba Contabilidad.</p></div>
}

function Pago({ l, id, rol, recargar }) {
  const [res, setRes] = useState(null)
  const [archivo, setArchivo] = useState(null)
  const subir = async () => { const fd = new FormData(); fd.append('archivo', archivo); setRes(await api.subir(`/api/liquidaciones/${id}/conciliar`, fd)); recargar() }
  return <div className="card"><h2>Pago y conciliación con el banco</h2>
    <p className="muted">Después de pagar en Galicia Office, suba el extracto o la rendición de acreditaciones (CSV/TXT), o tráigalo de Clarion. El sistema compara persona por persona lo liquidado contra lo acreditado.</p>
    {['rrhh', 'admin'].includes(rol) && <div className="row">
      <input type="file" accept=".csv,.txt" style={{ maxWidth: 320 }} onChange={(e) => setArchivo(e.target.files[0])} />
      <Accion className="btn primary" disabled={!archivo} onClick={subir}>Conciliar extracto</Accion>
      <Accion onClick={async () => { setRes(await api.post(`/api/liquidaciones/${id}/conciliar-clarion`)); recargar() }}>Conciliar con Clarion (Galicia 303-0)</Accion></div>}
    {res && <><div className={`alert ${res.diferencias ? 'bad' : 'good'}`}>Liquidado {pesos(res.total_liquidado)} · Pagado {pesos(res.total_pagado)} · {res.diferencias} diferencia(s)</div>
      <Tabla filas={res.detalle.filter((d) => d.estado !== 'ok')} cols={[{ t: 'Legajo', k: 'legajo' }, { t: 'Persona', k: 'nombre' }, { t: 'CBU', k: 'cbu' },
        { t: 'Liquidado', k: 'liquidado', r: (d) => pesos(d.liquidado), n: true }, { t: 'Pagado', k: 'pagado', r: (d) => pesos(d.pagado), n: true }, { t: 'Diferencia', k: 'diferencia', r: (d) => pesos(d.diferencia), n: true },
        { t: 'Estado', r: (d) => <Pill v={d.estado === 'ok' ? 'ok' : 'rechazada'} /> }]} vacio="Todo coincide" /></>}
    <h3 style={{ marginTop: 16 }}>Conciliaciones anteriores</h3>
    <Tabla filas={l.conciliaciones} cols={[{ t: 'Fecha', k: 'ts', r: (c) => fechaHora(c.ts) }, { t: 'Fuente', k: 'fuente' }, { t: 'Liquidado', k: 'total_liquidado', r: (c) => pesos(c.total_liquidado), n: true },
      { t: 'Pagado', k: 'total_pagado', r: (c) => pesos(c.total_pagado), n: true }, { t: 'Diferencias', k: 'diferencias', n: true }]} vacio="Sin conciliaciones" /></div>
}

export function Checklist({ clave, refId }) {
  const { datos, recargar } = useCarga(`/api/procedimientos/${clave}/${refId}`)
  if (!datos) return null
  return <div className="card"><div className="row"><h2 style={{ margin: 0 }}>{datos.titulo}</h2><span className="spacer" /><Pill v={datos.avance_pct === 100 ? 'ok' : 'pendiente'} /> {datos.avance_pct}%</div>
    {datos.pasos.map((p) => <div key={p.indice} className="row" style={{ padding: '8px 0', borderBottom: '1px solid var(--line)' }}>
      <input type="checkbox" style={{ width: 'auto' }} checked={p.hecho} onChange={async (e) => { await api.post(`/api/procedimientos/${clave}/${refId}/${p.indice}`, { hecho: e.target.checked }); recargar() }} />
      <div style={{ flex: 1 }}>{p.paso}<div className="small muted">{p.responsable}{p.por ? ` · ${p.por} ${fechaHora(p.ts)}` : ''}</div></div></div>)}</div>
}
