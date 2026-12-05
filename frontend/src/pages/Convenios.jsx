import { useState } from 'react'
import { api, fecha, pesos } from '../api'
import { Accion, Cargando, Encabezado, Formulario, Pill, Tabla, Tabs, useCarga } from '../components/ui'

export function Convenios() {
  const { datos, error, recargar } = useCarga('/api/convenios')
  const [sel, setSel] = useState(null)
  const conv = (datos || []).find((c) => c.id === sel) || (datos || [])[0]
  return (
    <div>
      <Encabezado titulo="Convenios y paritarias" sub="Escalas con vigencia, conceptos por fórmula y actualización desde el acuerdo firmado">
        <select value={conv?.id || ''} onChange={(e) => setSel(Number(e.target.value))} style={{ width: 260 }}>
          {(datos || []).map((c) => <option key={c.id} value={c.id}>{c.codigo} · {c.nombre}</option>)}</select>
      </Encabezado>
      <Cargando datos={datos} error={error} />
      {conv && <ConvenioDetalle conv={conv} recargar={recargar} />}
      <div className="card"><h2>Nuevo convenio</h2>
        <Formulario inicial={{ jornada_mensual_horas: 200, antiguedad_pct_anual: 1, presentismo_pct: 0, aporte_sindical_pct: 0, cuota_solidaria_pct: 0 }}
          onGuardar={async (v) => { await api.post('/api/convenios', v); recargar() }} textoBoton="Crear convenio"
          campos={[{ k: 'codigo', t: 'Código (ej. CCT 130/75)' }, { k: 'nombre', t: 'Nombre' }, { k: 'sindicato', t: 'Sindicato' },
            { k: 'jornada_mensual_horas', t: 'Horas mensuales', tipo: 'number' }, { k: 'antiguedad_pct_anual', t: 'Antigüedad % por año', tipo: 'number' },
            { k: 'presentismo_pct', t: 'Presentismo %', tipo: 'number' }, { k: 'aporte_sindical_pct', t: 'Aporte sindical %', tipo: 'number' },
            { k: 'cuota_solidaria_pct', t: 'Cuota solidaria %', tipo: 'number' }]} /></div>
    </div>
  )
}

function ConvenioDetalle({ conv, recargar }) {
  const [tab, setTab] = useState('escalas')
  const { datos: escalas, recargar: recEsc } = useCarga(`/api/convenios/${conv.id}/escalas`)
  const { datos: conceptos, recargar: recCon } = useCarga(`/api/convenios/${conv.id}/conceptos`)
  const { datos: docs, recargar: recDocs } = useCarga(`/api/convenios/${conv.id}/documentos`)
  const { datos: acts, recargar: recActs } = useCarga(`/api/convenios/${conv.id}/actualizaciones`)
  const { datos: vars } = useCarga('/api/formulas/variables')
  return (
    <>
      <div className="card"><h2>{conv.nombre}</h2>
        <p className="muted">Jornada {conv.jornada_mensual_horas} h · antigüedad {conv.antiguedad_pct_anual}% por año · presentismo {conv.presentismo_pct}% · aporte sindical {conv.aporte_sindical_pct}%</p>
        <Formulario inicial={conv} textoBoton="Guardar parámetros del convenio" onGuardar={async (v) => { await api.put(`/api/convenios/${conv.id}`, v); recargar() }}
          campos={[{ k: 'codigo', t: 'Código' }, { k: 'nombre', t: 'Nombre' }, { k: 'sindicato', t: 'Sindicato' }, { k: 'jornada_mensual_horas', t: 'Horas mensuales', tipo: 'number' },
            { k: 'antiguedad_pct_anual', t: 'Antigüedad %', tipo: 'number' }, { k: 'presentismo_pct', t: 'Presentismo %', tipo: 'number' },
            { k: 'aporte_sindical_pct', t: 'Aporte sindical %', tipo: 'number' }, { k: 'cuota_solidaria_pct', t: 'Cuota solidaria %', tipo: 'number' }]} /></div>
      <Tabs actual={tab} onChange={setTab} tabs={[['escalas', 'Escalas salariales'], ['paritaria', 'Cargar acuerdo paritario'], ['conceptos', 'Conceptos y fórmulas'], ['docs', 'Texto del convenio']]} />
      {tab === 'escalas' && <div className="card">
        <Tabla filas={escalas} cols={[{ t: 'Categoría', k: 'categoria' }, { t: 'Vigente desde', k: 'vigente_desde', r: (e) => fecha(e.vigente_desde) }, { t: 'Básico', k: 'basico', r: (e) => pesos(e.basico), n: true },
          { t: 'Origen', r: (e) => e.documento_id ? `Acuerdo #${e.documento_id}` : 'manual' }]} />
        <h3 style={{ marginTop: 14 }}>Nueva categoría</h3>
        <Formulario inicial={{ vigente_desde: new Date().toISOString().slice(0, 8) + '01' }} textoBoton="Agregar categoría"
          onGuardar={async (v) => { await api.post(`/api/convenios/${conv.id}/categorias`, v); recEsc(); recargar() }}
          campos={[{ k: 'nombre', t: 'Categoría' }, { k: 'basico', t: 'Básico', tipo: 'number' }, { k: 'vigente_desde', t: 'Vigente desde', tipo: 'date' }]} /></div>}
      {tab === 'paritaria' && <Paritaria conv={conv} acts={acts} onListo={() => { recActs(); recEsc(); recCon(); recDocs(); recargar() }} />}
      {tab === 'conceptos' && <div className="card">
        <Tabla filas={conceptos} cols={[{ t: 'Cód.', k: 'codigo' }, { t: 'Concepto', k: 'nombre' }, { t: 'Tipo', k: 'tipo' }, { t: 'Fórmula', r: (c) => <code>{c.formula}</code> },
          { t: 'Condición', r: (c) => <code>{c.condicion}</code> }, { t: 'Vigencia', r: (c) => `${fecha(c.vigente_desde)} → ${fecha(c.vigente_hasta)}` },
          { t: 'Base legal', k: 'base_legal' }, { t: 'Activo', r: (c) => c.activo ? <Pill v="ok" /> : <Pill v="anulada" /> }]} vacio="Sin conceptos propios" />
        <h3 style={{ marginTop: 14 }}>Nuevo concepto</h3>
        {vars && <p className="small muted">Variables: {Object.keys(vars.variables).join(', ')}. Funciones: {vars.funciones.join(', ')}.</p>}
        <Formulario inicial={{ tipo: 'REM', activo: true }} textoBoton="Agregar concepto" onGuardar={async (v) => { await api.post(`/api/convenios/${conv.id}/conceptos`, v); recCon() }}
          campos={[{ k: 'codigo', t: 'Código (1xxx rem, 2xxx no rem, 3xxx desc.)' }, { k: 'nombre', t: 'Nombre' },
            { k: 'tipo', t: 'Tipo', opciones: [['REM', 'Remunerativo'], ['NOREM', 'No remunerativo'], ['DESC', 'Descuento']] },
            { k: 'formula', t: 'Fórmula (ej. basico * 0.05)' }, { k: 'condicion', t: 'Condición (opcional, ej. ausencias == 0)' },
            { k: 'base_legal', t: 'Base legal (artículo del CCT / acuerdo)' }, { k: 'vigente_desde', t: 'Desde', tipo: 'date' }, { k: 'vigente_hasta', t: 'Hasta', tipo: 'date' },
            { k: 'activo', t: 'Activo', tipo: 'checkbox' }]} /></div>}
      {tab === 'docs' && <Documentos conv={conv} docs={docs} onListo={recDocs} />}
    </>
  )
}

function Paritaria({ conv, acts, onListo }) {
  const { datos: cats } = useCarga('/api/convenios')
  const [archivo, setArchivo] = useState(null)
  const [titulo, setTitulo] = useState('')
  const [fechaFirma, setFechaFirma] = useState('')
  const [prop, setProp] = useState(null)
  const categorias = (cats || []).find((c) => c.id === conv.id)?.categorias || []
  const pend = (acts || []).find((a) => a.estado === 'pendiente')
  const actual = prop || (pend && { id: pend.id, propuesta: pend.propuesta, metodo: pend.metodo })
  const editar = (fn) => setProp({ ...actual, propuesta: fn(structuredClone(actual.propuesta)) })
  return (
    <div className="card"><h2>Actualizar por acuerdo paritario</h2>
      <p className="muted">Suba el PDF del acuerdo firmado. El sistema lee la escala (y, si hay IA configurada, también las sumas no remunerativas), le muestra la propuesta y sólo se aplica cuando usted la aprueba. Los meses ya liquidados generan retroactivos automáticos para la próxima liquidación.</p>
      <div className="grid g4">
        <label>Título<input value={titulo} onChange={(e) => setTitulo(e.target.value)} placeholder="Acuerdo salarial abril 2027" /></label>
        <label>Fecha de firma<input type="date" value={fechaFirma} onChange={(e) => setFechaFirma(e.target.value)} /></label>
        <label>PDF o texto<input type="file" accept="application/pdf,.txt" onChange={(e) => setArchivo(e.target.files[0])} /></label></div>
      <Accion className="btn primary" disabled={!archivo || !titulo} onClick={async () => {
        const fd = new FormData(); fd.append('archivo', archivo); fd.append('titulo', titulo); fd.append('tipo', 'ACUERDO'); if (fechaFirma) fd.append('fecha_firma', fechaFirma)
        const r = await api.subir(`/api/convenios/${conv.id}/documentos`, fd); setProp(r.actualizacion); onListo()
      }}>Leer acuerdo</Accion>
      {actual && <div style={{ marginTop: 18 }}>
        <h3>Propuesta ({actual.metodo === 'ia' ? 'leída con IA' : 'lectura automática'})</h3>
        <div className="alert">{actual.propuesta.notas}</div>
        <div className="row" style={{ marginBottom: 8 }}>Vigencia de cada columna:
          {(actual.propuesta.vigencias || []).map((v, i) => <input key={i} type="date" value={v} style={{ width: 160 }} onChange={(e) => editar((p) => { p.vigencias[i] = e.target.value; return p })} />)}
          <button className="btn" onClick={() => editar((p) => { (p.vigencias ||= []).push(''); return p })}>+ columna</button></div>
        <Tabla filas={actual.propuesta.filas.map((f, i) => ({ ...f, i }))} cols={[{ t: 'Texto leído', k: 'texto' },
          { t: 'Categoría', r: (f) => <select value={f.categoria_id || ''} onChange={(e) => editar((p) => { p.filas[f.i].categoria_id = e.target.value ? Number(e.target.value) : null; return p })}>
            <option value="">(ignorar)</option>{categorias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}</select> },
          { t: 'Importes', r: (f) => f.importes.map((x) => pesos(x)).join(' · ') }]} />
        {(actual.propuesta.conceptos || []).length > 0 && <><h3>Conceptos nuevos</h3><Tabla filas={actual.propuesta.conceptos} cols={[{ t: 'Cód.', k: 'codigo' }, { t: 'Nombre', k: 'nombre' },
          { t: 'Tipo', k: 'tipo' }, { t: 'Fórmula', k: 'formula' }, { t: 'Desde', k: 'vigente_desde' }, { t: 'Hasta', k: 'vigente_hasta' }]} /></>}
        <Accion className="btn primary" confirmar="Se cargan las escalas y conceptos y se generan los retroactivos. ¿Confirma?" onClick={async () => {
          const r = await api.post(`/api/convenios/actualizaciones/${actual.id}/aplicar`, { propuesta: actual.propuesta })
          alert(`Aplicado: ${r.escalas} escalas, ${r.conceptos} conceptos, ${r.retroactivos} retroactivos.${r.errores.length ? '\n' + r.errores.join('\n') : ''}`)
          setProp(null); onListo()
        }}>Aprobar y aplicar</Accion>
      </div>}
      <h3 style={{ marginTop: 18 }}>Historial</h3>
      <Tabla filas={acts} cols={[{ t: '#', k: 'id' }, { t: 'Documento', k: 'documento_id' }, { t: 'Método', k: 'metodo' }, { t: 'Estado', k: 'estado', r: (a) => <Pill v={a.estado} /> },
        { t: 'Resultado', r: (a) => a.resultado?.escalas != null ? `${a.resultado.escalas} escalas · ${a.resultado.conceptos} conceptos · ${a.resultado.retroactivos} retro.` : '' }]} vacio="Sin actualizaciones" />
    </div>
  )
}

function Documentos({ conv, docs, onListo }) {
  const [archivo, setArchivo] = useState(null)
  const [titulo, setTitulo] = useState('')
  const [buscar, setBuscar] = useState('')
  const [res, setRes] = useState(null)
  return <div className="card"><h2>Texto del convenio y resoluciones</h2>
    <div className="row"><input placeholder="Título (ej. CCT 130/75 texto ordenado)" value={titulo} onChange={(e) => setTitulo(e.target.value)} style={{ maxWidth: 320 }} />
      <input type="file" accept="application/pdf,.txt" onChange={(e) => setArchivo(e.target.files[0])} style={{ maxWidth: 280 }} />
      <Accion disabled={!archivo || !titulo} onClick={async () => { const fd = new FormData(); fd.append('archivo', archivo); fd.append('titulo', titulo); fd.append('tipo', 'CCT'); await api.subir(`/api/convenios/${conv.id}/documentos`, fd); onListo() }}>Subir</Accion></div>
    <Tabla filas={docs} cols={[{ t: 'Tipo', k: 'tipo' }, { t: 'Título', k: 'titulo' }, { t: 'Firma', k: 'fecha_firma', r: (d) => fecha(d.fecha_firma) },
      { t: 'Buscar en el texto', r: (d) => <div className="row"><input value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="antigüedad, presentismo…" style={{ width: 200 }} />
        <Accion onClick={async () => setRes(await api.get(`/api/convenios/documentos/${d.id}/texto?buscar=${encodeURIComponent(buscar)}`))}>Buscar</Accion></div> }]} vacio="Sin documentos" />
    {res && <div className="card" style={{ marginTop: 12 }}><h3>{res.titulo}</h3>{(res.coincidencias || []).map((l, i) => <p key={i} className="small">{l}</p>)}
      {res.coincidencias && !res.coincidencias.length && <span className="muted">Sin coincidencias</span>}</div>}</div>
}

export function Puestos({ usuario }) {
  const { datos, recargar } = useCarga('/api/puestos')
  const [sel, setSel] = useState(null)
  const p = (datos || []).find((x) => x.id === sel)
  const edita = ['rrhh', 'admin'].includes(usuario.rol)
  const campos = [{ k: 'nombre', t: 'Puesto' }, { k: 'area', t: 'Área' }, { k: 'nivel', t: 'Nivel', tipo: 'number', num: true },
    { k: 'reporta_a_id', t: 'Reporta a', num: true, opciones: [['', '—'], ...(datos || []).map((x) => [x.id, x.nombre])] },
    { k: 'siguiente_puesto_id', t: 'Próximo puesto (carrera)', num: true, opciones: [['', '—'], ...(datos || []).map((x) => [x.id, x.nombre])] },
    { k: 'objetivo', t: 'Objetivo del puesto', tipo: 'textarea' }, { k: 'tareas', t: 'Tareas y responsabilidades', tipo: 'textarea' },
    { k: 'procedimientos', t: 'Manual de procedimientos', tipo: 'textarea' }, { k: 'competencias', t: 'Competencias requeridas', tipo: 'textarea' },
    { k: 'requisitos_ascenso', t: 'Requisitos para el ascenso', tipo: 'textarea' }]
  return (
    <div>
      <Encabezado titulo="Puestos, manuales y carrera" sub="Descripción de cada puesto, sus procedimientos y el camino de crecimiento" />
      <div className="card"><Tabla filas={datos} onFila={(x) => setSel(x.id)} cols={[{ t: 'Puesto', k: 'nombre' }, { t: 'Área', k: 'area' }, { t: 'Nivel', k: 'nivel', n: true },
        { t: 'Ocupantes', k: 'ocupantes', n: true }, { t: 'Manual', r: (x) => x.procedimientos ? <Pill v="ok" /> : <Pill v="pendiente" /> }]} /></div>
      {edita && <div className="card"><h2>{p ? `Editar: ${p.nombre}` : 'Nuevo puesto'}</h2>
        <Formulario inicial={p || { nivel: 1 }} campos={campos} onGuardar={async (v) => { p ? await api.put(`/api/puestos/${p.id}`, v) : await api.post('/api/puestos', v); recargar() }} />
        {p && <button className="btn" onClick={() => setSel(null)}>Nuevo puesto</button>}</div>}
    </div>
  )
}
