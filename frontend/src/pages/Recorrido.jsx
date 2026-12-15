// El mes de sueldos (15/12/2026): el flujograma que guía a RRHH paso a paso y que mira la Dirección.
// Las nueve etapas del procedimiento mensual en orden, cada una con su estado real; al tocar una se abre debajo qué
// tiene, quién la hace, los pasos de la lista de control y el botón para entrar a la pantalla donde se hace.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, periodoActual, pesos } from '../api'
import { Cargando, useCarga } from '../components/ui'

const ETQ = { ok: 'Hecho', no: 'Para resolver', av: 'En curso', pend: 'Todavía no' }

function mesAnterior() {
  const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1)
  return d.toISOString().slice(0, 7)
}
const MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre']
const mesL = (p) => `${MESES[+p.slice(5, 7) - 1]} de ${p.slice(0, 4)}`

export default function Recorrido({ usuario }) {
  // Se liquida el mes que terminó: hasta el día 15 se propone el mes anterior.
  const [periodo, setPeriodo] = useState(new Date().getDate() <= 15 ? mesAnterior() : periodoActual())
  const { datos, error, recargar } = useCarga(`/api/tablero/recorrido?periodo=${periodo}`, [periodo])
  const [sel, setSel] = useState(null)
  const N = datos?.nodos || []
  const elegido = N.find((n) => n.id === sel) || N.find((n) => n.id === datos?.actual) || N[0]
  const faltan = N.filter((n) => n.e !== 'ok').length
  const titular = !datos ? '' : !datos.liquidacion ? `Para liquidar ${mesL(periodo)}, empezá por las novedades`
    : faltan === 0 ? `${mesL(periodo)[0].toUpperCase() + mesL(periodo).slice(1)} está cerrado`
      : `${mesL(periodo)[0].toUpperCase() + mesL(periodo).slice(1)}: sigue «${N.find((n) => n.id === datos.actual)?.n}»`
  const caja = (n, i) => (
    <div key={n.id} className={`rc-c${i === 4 ? ' fila' : ''}${i === N.length - 1 ? ' ult' : ''}`}>
      <button type="button" className={`rc-n ${n.e}${n.id === datos.actual ? ' sig' : ''}${n.id === elegido?.id ? ' sel' : ''}${i === N.length - 1 ? ' negro' : ''}`}
        onClick={() => setSel(n.id)} aria-pressed={n.id === elegido?.id}>
        <span className="rc-q">{n.orden} · {n.responsable}{n.id === datos.actual && <em> · ahora</em>}</span>
        <b>{n.n}</b>
        <small><i className={`rc-p ${n.e}`} />{n.t}</small>
      </button>
    </div>)
  return (
    <div className="rc">
      <div className="rc-sobre">El mes de sueldos · {mesL(periodo)}</div>
      <div className="rc-top">
        <h1 className="rc-tit">{titular || 'El mes de sueldos'}</h1>
        <label className="rc-mes">Mes que se liquida<input type="month" value={periodo} onChange={(e) => { setPeriodo(e.target.value); setSel(null) }} /></label>
      </div>
      <p className="rc-baj">Cada etapa se pone en «hecho» sola cuando el sistema lo comprueba; lo que se hace afuera (ARCA, el banco, la rúbrica) se marca en su lista. Tocá una etapa para ver qué tiene y entrar.
        {datos?.liquidacion && <> Liquidación: {datos.liquidacion.recibos} recibos · neto {pesos(datos.liquidacion.neto)}.</>}</p>
      <Cargando datos={datos} error={error} />
      {datos && <>
        <div className="rc-g">{N.slice(0, 5).map(caja)}<div className="rc-v" aria-hidden="true" />{N.slice(5).map((n, i) => caja(n, i + 5))}
          <div className="rc-ley">{Object.entries(ETQ).map(([k, t]) => <span key={k}><i className={`rc-p ${k}`} />{t}</span>)}</div></div>
        {elegido && <div className="rc-d">
          <div>
            <div className="rc-k1">Etapa {elegido.orden} de {N.length} · {elegido.responsable}</div>
            <h2>{elegido.n}</h2>
            <p>{elegido.d}</p>
            <div className="rc-acc"><Link className="rc-bt pri" to={elegido.ir}>Entrar a «{elegido.n}»</Link>
              {elegido.ir !== '/liquidaciones' && datos.liquidacion && !elegido.ir.startsWith('/liquidaciones/') && <Link className="rc-bt" to={`/liquidaciones/${datos.liquidacion.id}`}>Ver la liquidación</Link>}</div>
          </div>
          <div>
            <div className="rc-k">Estado</div>
            <p className="rc-e"><i className={`rc-p ${elegido.e}`} />{elegido.t}</p>
            {elegido.pasos.length > 0 && <>
              <div className="rc-k">Lista de control</div>
              <ul className="rc-l">{elegido.pasos.map((p) => (
                <li key={p.indice}><label>
                  <input type="checkbox" checked={p.hecho} disabled={!datos.puede_marcar}
                    onChange={async (e) => { await api.post(`/api/procedimientos/mensual/${datos.liquidacion.id}/${p.indice}`, { hecho: e.target.checked }); recargar() }} />
                  <span>{p.paso}<small>{p.responsable}</small></span></label></li>))}</ul></>}
            {!datos.liquidacion && <p className="rc-nota">La lista de control aparece cuando se crea la liquidación del mes.</p>}
          </div>
        </div>}
      </>}
    </div>
  )
}
