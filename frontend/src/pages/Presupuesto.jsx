// Presupuesto de personal (15/12/2026): dotación y costo laboral por sucursal y mes del ejercicio (julio a junio), contra lo
// liquidado. RRHH lo propone desde la última liquidación (dotación activa × costo por persona, con aumentos y aguinaldo),
// lo ajusta celda por celda y la Dirección lo aprueba. Se compara en los mismos meses: los que ya tienen liquidación.
import { useState } from 'react'
import { api } from '../api'
import { Cargando, useCarga } from '../components/ui'

const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
const CORTO = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
const mesL = (p) => `${MESES[+p.slice(5, 7) - 1]} de ${p.slice(0, 4)}`
const mesC = (p) => `${CORTO[+p.slice(5, 7) - 1]} ${p.slice(2, 4)}`
const ejDe = (d = new Date()) => d.getMonth() >= 6 ? d.getFullYear() + 1 : d.getFullYear()
const n0 = (v) => Number(v || 0).toLocaleString('es-AR', { maximumFractionDigits: 0 })
const $ = (v) => v == null ? '—' : '$ ' + n0(v)
const $c = (v) => { const a = Math.abs(v || 0); return (v < 0 ? '−' : '') + '$ ' + (a >= 1e9 ? (a / 1e9).toLocaleString('es-AR', { maximumFractionDigits: 1 }) + ' mil M' : a >= 1e6 ? (a / 1e6).toLocaleString('es-AR', { maximumFractionDigits: 1 }) + ' M' : n0(a)) }
const pct = (v) => v == null ? '' : `${v > 0 ? '+' : ''}${v.toLocaleString('es-AR', { maximumFractionDigits: 1 })} %`
const fechaC = (iso) => iso ? new Date(iso).toLocaleDateString('es-AR') : ''

export default function Presupuesto() {
  const [ej, setEj] = useState(ejDe())
  const { datos: D, error, setDatos } = useCarga(`/api/presupuesto/personal?ejercicio=${ej}`, [ej])
  const [vista, setVista] = useState('costo')
  const [edit, setEdit] = useState(null)          // {sid, m, v}
  const [prop, setProp] = useState(null)          // {base, aumentos}
  const [msg, setMsg] = useState(null)
  const [motivo, setMotivo] = useState('')
  const enviar = async (ruta, cuerpo, ok) => {
    setMsg(null)
    try { setDatos(await api.post(ruta, { ejercicio: ej, ...cuerpo })); ok && setMsg({ t: ok }) } catch (e) { setMsg({ t: e.message, mal: true }) }
  }
  if (!D) return <div className="rc"><Cargando datos={D} error={error} /></div>
  const T = D.total, M = D.meses, S = D.sucursales, hay = !!D.estado, conReal = D.meses_con_real
  const ult = conReal[conReal.length - 1]
  const peor = T.desvio > 0
  const titular = !hay ? `Todavía no hay presupuesto de personal para el ejercicio ${ej - 1}/${String(ej).slice(2)}`
    : !conReal.length ? `Presupuesto del ejercicio: ${$c(T.anual)} en costo laboral`
      : Math.abs(T.desvio) < 1 ? `Costo laboral a ${mesL(ult)}: igual a lo presupuestado`
        : `Costo laboral a ${mesL(ult)}: ${$c(Math.abs(T.desvio))} ${peor ? 'por encima' : 'por debajo'} de lo presupuestado`
  // barras: real contra presupuesto en los meses con liquidación
  const vals = S.flatMap((s) => [s.real, s.ppto]), mx = Math.max(1, ...vals)
  const barras = S.filter((s) => s.real || s.ppto)
  const celda = (s, m) => {
    const c = s.meses[m], esReal = conReal.includes(m)
    if (vista === 'costo') return { v: c.ppto_costo, r: esReal ? c.real_costo || 0 : null, k: 'costo' }
    return { v: c.ppto_personas, r: esReal ? c.real_personas || 0 : null, k: 'personas' }
  }
  const guardarCelda = async () => {
    const v = Number(String(edit.v).replace(/\./g, '').replace(',', '.'))
    if (!Number.isFinite(v) || v < 0) { setMsg({ t: 'Poné un número válido.', mal: true }); return }
    await enviar('/api/presupuesto/personal/celda', { periodo: edit.m, sucursal_id: edit.sid, [vista === 'costo' ? 'costo' : 'personas']: vista === 'costo' ? v : Math.round(v) })
    setEdit(null)
  }
  return (
    <div className="rc pp">
      <div className="rc-sobre">Presupuesto de personal · ejercicio {ej - 1}/{String(ej).slice(2)}</div>
      <div className="rc-top">
        <h1 className="rc-tit">{titular}</h1>
        <div className="pp-ej">
          <button type="button" className="btn" onClick={() => setEj(ej - 1)} aria-label="Ejercicio anterior">‹</button>
          <span>{ej - 1}/{String(ej).slice(2)}</span>
          <button type="button" className="btn" onClick={() => setEj(ej + 1)} aria-label="Ejercicio siguiente">›</button>
        </div>
      </div>
      <p className="rc-baj">
        La dotación y el costo laboral (remunerativo, no remunerativo y contribuciones) de cada sucursal, mes por mes, contra lo liquidado.
        {hay && conReal.length > 0 && <> Se comparan los meses que ya tienen liquidación: {conReal.map(mesC).join(', ')}.</>}
        {!hay && ' RRHH lo arma desde la última liquidación: la dotación activa de cada sucursal por su costo por persona, con los aumentos de paritaria y el aguinaldo; después lo aprueba la Dirección.'}
      </p>
      <div className="pp-estado">
        {hay && (D.estado === 'aprobado'
          ? <span className="pp-sello ok"><i />Aprobado por la Dirección{D.aprobado_por ? ` (${D.aprobado_por}, ${fechaC(D.aprobado_ts)})` : ''}</span>
          : <span className="pp-sello av"><i />Borrador: falta la aprobación de la Dirección</span>)}
        {hay && D.base && <span className="pp-meta">Base: liquidación de {mesL(D.base)}{Object.keys(D.aumentos).length ? ` · aumentos: ${Object.entries(D.aumentos).map(([m, v]) => `${mesC(m)} ${pct(v)}`).join(', ')}` : ''}{D.propuesto_por ? ` · propuesto por ${D.propuesto_por}` : ''}</span>}
        <span className="spacer" />
        {D.puede_editar && <button type="button" className="btn" onClick={() => setProp(prop ? null : { base: '', aumentos: { ...D.aumentos } })}>{hay ? 'Volver a proponer' : 'Proponer desde la última liquidación'}</button>}
        {D.puede_aprobar && hay && D.estado !== 'aprobado' && <button type="button" className="btn primary" onClick={() => enviar('/api/presupuesto/personal/aprobar', {}, 'Presupuesto aprobado.')}>Aprobar el presupuesto</button>}
      </div>
      {D.puede_aprobar && D.estado === 'aprobado' && <details className="pp-reabrir"><summary>Reabrir el presupuesto</summary>
        <div className="row"><input placeholder="Por qué se reabre (por ejemplo, paritaria nueva)" value={motivo} onChange={(e) => setMotivo(e.target.value)} />
          <button type="button" className="btn danger" onClick={() => enviar('/api/presupuesto/personal/reabrir', { motivo }, 'Presupuesto reabierto: RRHH puede ajustarlo.')}>Reabrir</button></div></details>}
      {msg && <div className={`alert${msg.mal ? ' bad' : ' good'}`}>{msg.t}</div>}
      {prop && <div className="pp-prop">
        <h3>Proponer desde lo real</h3>
        <p className="small muted">Toma la dotación activa de cada sucursal y el costo por persona de la liquidación mensual de base. Los aumentos rigen desde su mes y se acumulan; junio y diciembre suman medio mes de aguinaldo. {hay && 'Reemplaza el borrador actual.'}</p>
        <label>Liquidación de base (vacío = la última calculada)<input type="month" value={prop.base} onChange={(e) => setProp({ ...prop, base: e.target.value })} style={{ maxWidth: 200 }} /></label>
        <div className="pp-aum">{M.map((m) => <label key={m}>{mesC(m)}<input inputMode="decimal" placeholder="0 %" value={prop.aumentos[m] ?? ''}
          onChange={(e) => setProp({ ...prop, aumentos: { ...prop.aumentos, [m]: e.target.value } })} /></label>)}</div>
        <div className="row"><button type="button" className="btn primary" onClick={async () => {
          const aum = Object.fromEntries(Object.entries(prop.aumentos).filter(([, v]) => v !== '' && v != null).map(([k, v]) => [k, Number(String(v).replace(',', '.'))]))
          await enviar('/api/presupuesto/personal/proponer', { aumentos: aum, base: prop.base || null }, 'Propuesta armada. Revisala y pedí la aprobación de la Dirección.'); setProp(null)
        }}>Armar la propuesta</button><button type="button" className="btn" onClick={() => setProp(null)}>Cancelar</button></div>
      </div>}

      {hay && conReal.length > 0 && <section className="pp-sec">
        <h2>Cada sucursal contra su presupuesto</h2>
        <p className="pp-baj">Costo laboral liquidado contra lo presupuestado en los mismos meses. La marca negra es el presupuesto.</p>
        <div className="pp-tw"><table className="pp-t">
          <thead><tr><th>Sucursal</th><th className="pp-bc" /><th className="n">Liquidado</th><th className="n">Presupuesto</th><th className="n">Desvío</th><th className="n pp-x">Personas</th><th className="n pp-x">Año presupuestado</th></tr></thead>
          <tbody>{barras.map((s) => <tr key={s.id}>
            <td>{s.nombre}</td>
            <td className="pp-bc"><div className="pp-b"><b className={s.ppto && s.real > s.ppto ? 'mal' : ''} style={{ width: `${100 * s.real / mx}%` }} />{s.ppto > 0 && <i style={{ left: `${100 * s.ppto / mx}%` }} title={`Presupuesto ${$(s.ppto)}`} />}</div></td>
            <td className="n">{$c(s.real)}</td><td className="n">{s.con_ppto ? $c(s.ppto) : <em className="muted">sin presupuesto</em>}</td>
            <td className={`n ${s.ppto ? (s.desvio > 0 ? 'mal' : 'bien') : ''}`}>{s.ppto ? <>{$c(s.desvio)} <small>{pct(s.desvio_pct)}</small></> : ''}</td>
            <td className="n pp-x">{s.personas_real ?? '—'}{s.personas_ppto != null && <small> / {s.personas_ppto}</small>}</td>
            <td className="n pp-x">{s.con_ppto ? $c(s.anual) : ''}</td></tr>)}</tbody>
          <tfoot><tr><td>Total</td><td className="pp-bc" /><td className="n">{$c(T.real)}</td><td className="n">{$c(T.ppto)}</td>
            <td className={`n ${T.desvio > 0 ? 'mal' : 'bien'}`}>{$c(T.desvio)} <small>{pct(T.desvio_pct)}</small></td>
            <td className="n pp-x">{T.personas_real ?? '—'}{T.personas_ppto != null && <small> / {T.personas_ppto}</small>}</td><td className="n pp-x">{$c(T.anual)}</td></tr></tfoot>
        </table></div>
        <p className="pp-ley"><span><b />Liquidado</span><span><i />Presupuesto</span><span>Personas: con recibo / presupuestadas, en {ult ? mesL(ult) : '—'}</span></p>
      </section>}

      {hay && <section className="pp-sec">
        <h2>Mes a mes</h2>
        <div className="pp-seg" role="group">{[['costo', 'Costo laboral'], ['personas', 'Personas']].map(([k, t]) =>
          <button type="button" key={k} className={vista === k ? 'on' : ''} onClick={() => { setVista(k); setEdit(null) }}>{t}</button>)}</div>
        <p className="pp-baj">{vista === 'costo' ? 'Presupuesto de cada mes; debajo, en los meses liquidados, lo real.' : 'Dotación presupuestada; debajo, en los meses liquidados, las personas con recibo.'}
          {D.puede_editar && ' Tocá una celda para ajustarla.'}</p>
        <div className="pp-tw"><table className="pp-t pp-m">
          <thead><tr><th>Sucursal</th>{M.map((m) => <th key={m} className={`n${conReal.includes(m) ? ' liq' : ''}`}>{mesC(m)}</th>)}<th className="n">Año</th></tr></thead>
          <tbody>{S.map((s) => <tr key={s.id}><td>{s.nombre}</td>{M.map((m) => {
            const c = celda(s, m), ed = edit && edit.sid === s.id && edit.m === m
            return <td key={m} className={`n${conReal.includes(m) ? ' liq' : ''}`}>
              {ed ? <form onSubmit={(e) => { e.preventDefault(); guardarCelda() }}><input autoFocus inputMode="decimal" value={edit.v} onChange={(e) => setEdit({ ...edit, v: e.target.value })} onBlur={() => setEdit(null)} onKeyDown={(e) => e.key === 'Escape' && setEdit(null)} /></form>
                : <button type="button" className="pp-c" disabled={!D.puede_editar} onClick={() => setEdit({ sid: s.id, m, v: c.v ?? '' })}>
                  {c.v == null ? '·' : vista === 'costo' ? $c(c.v) : c.v}</button>}
              {c.r != null && <small className={c.v != null && c.r > c.v ? 'mal' : ''}>{vista === 'costo' ? $c(c.r) : c.r}</small>}</td>
          })}<td className="n"><b>{vista === 'costo' ? $c(s.anual) : ''}</b></td></tr>)}</tbody>
          <tfoot><tr><td>Total</td>{M.map((m) => { const t = D.por_mes[m]; return <td key={m} className={`n${conReal.includes(m) ? ' liq' : ''}`}>
            {vista === 'costo' ? $c(t.ppto) : t.ppto_personas}{t.real != null && <small className={(vista === 'costo' ? t.real > t.ppto : t.real_personas > t.ppto_personas) ? 'mal' : ''}>{vista === 'costo' ? $c(t.real) : t.real_personas}</small>}</td> })}
            <td className="n"><b>{vista === 'costo' ? $c(T.anual) : ''}</b></td></tr></tfoot>
        </table></div>
      </section>}
    </div>
  )
}
