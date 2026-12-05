import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fecha, fechaHora, hoy, pesos } from '../api'
import { Accion, Cargando, Encabezado, Formulario, Pill, Selector, Tabla, Tabs, useCarga } from '../components/ui'
import { Checklist } from './Liquidaciones'

export function Personas({ usuario }) {
  const { datos, error } = useCarga('/api/empleados')
  const [q, setQ] = useState('')
  const [nuevo, setNuevo] = useState(false)
  const nav = useNavigate()
  return (
    <div>
      <Encabezado titulo="Personas y legajos" sub={datos ? `${datos.length} activos` : ''}>
        <input placeholder="Buscar" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: 220 }} />
        {['rrhh', 'admin'].includes(usuario.rol) && <button className="btn primary" onClick={() => setNuevo(!nuevo)}>Nuevo legajo</button>}
      </Encabezado>
      {nuevo && <div className="card"><h2>Nuevo legajo</h2><FormEmpleado onGuardado={(e) => nav(`/personas/${e.id}`)} /></div>}
      <Cargando datos={datos} error={error} />
      <div className="card"><Tabla filas={(datos || []).filter((e) => !q || JSON.stringify(e).toLowerCase().includes(q.toLowerCase()))}
        onFila={(e) => nav(`/personas/${e.id}`)} cols={[
          { t: 'Legajo', k: 'legajo' }, { t: 'Nombre', k: 'nombre_completo' }, { t: 'Sucursal', k: 'sucursal' }, { t: 'Negocio', k: 'negocio' },
          { t: 'Puesto', k: 'puesto' }, { t: 'Convenio', r: (e) => e.convenio ? `${e.convenio} · ${e.categoria}` : 'Fuera de convenio' },
          { t: 'Ingreso', k: 'fecha_ingreso', r: (e) => fecha(e.fecha_ingreso) }]} /></div>
    </div>
  )
}

function FormEmpleado({ inicial, onGuardado }) {
  const { datos: suc } = useCarga('/api/sucursales')
  const { datos: conv } = useCarga('/api/convenios')
  const { datos: puestos } = useCarga('/api/puestos')
  const { datos: emps } = useCarga('/api/empleados')
  if (!suc || !conv || !puestos) return null
  const cats = conv.flatMap((c) => c.categorias.map((k) => [k.id, `${c.codigo} · ${k.nombre}`]))
  return <Formulario inicial={inicial || { fecha_ingreso: hoy(), dias_laborables: '1,2,3,4,5', horario_entrada: '08:00', horario_salida: '17:00', hijos: 0 }}
    onGuardar={async (v) => {
      const cat = conv.flatMap((c) => c.categorias.map((k) => ({ ...k, convenio_id: c.id }))).find((k) => k.id === Number(v.categoria_id))
      const cuerpo = { ...v, convenio_id: cat ? cat.convenio_id : null, categoria_id: cat ? cat.id : null }
      const r = inicial ? await api.put(`/api/empleados/${inicial.id}`, cuerpo) : await api.post('/api/empleados', cuerpo)
      onGuardado?.(r)
    }}
    campos={[{ k: 'legajo', t: 'Legajo' }, { k: 'apellido', t: 'Apellido' }, { k: 'nombre', t: 'Nombre' }, { k: 'cuil', t: 'CUIL' },
      { k: 'email', t: 'Email' }, { k: 'telefono', t: 'Teléfono' }, { k: 'fecha_ingreso', t: 'Ingreso', tipo: 'date' },
      { k: 'fecha_nacimiento', t: 'Nacimiento (cumpleaños en el muro)', tipo: 'date' },
      { k: 'sucursal_id', t: 'Sucursal', num: true, opciones: [['', '—'], ...suc.map((s) => [s.id, s.nombre])] },
      { k: 'puesto_id', t: 'Puesto', num: true, opciones: [['', '—'], ...puestos.map((p) => [p.id, p.area ? `${p.nombre} · ${p.area}` : p.nombre])] },
      { k: 'categoria_id', t: 'Convenio y categoría', num: true, opciones: [['', 'Fuera de convenio'], ...cats] },
      { k: 'sueldo_fuera_convenio', t: 'Sueldo fuera de convenio', tipo: 'number' },
      { k: 'jefe_id', t: 'Jefe directo', num: true, opciones: [['', '—'], ...(emps || []).map((e) => [e.id, e.nombre_completo])] },
      { k: 'cbu', t: 'CBU' }, { k: 'obra_social', t: 'Obra social' }, { k: 'obra_social_codigo', t: 'Código obra social' },
      { k: 'horario_entrada', t: 'Entrada', tipo: 'time' }, { k: 'horario_salida', t: 'Salida', tipo: 'time' },
      { k: 'dias_laborables', t: 'Días laborables (1=lun … 7=dom)' }, { k: 'hijos', t: 'Hijos', tipo: 'number', num: true },
      { k: 'conyuge', t: 'Cónyuge a cargo', tipo: 'checkbox' }, { k: 'clarion_usuario_id', t: 'Usuario en Clarion (Aud_Usuario)', tipo: 'number', num: true },
      { k: 'clarion_vendedor_id', t: 'IdVendedor en Clarion', tipo: 'number', num: true }]} />
}

export function Legajo({ usuario }) {
  const { id } = useParams()
  const { datos, error, recargar } = useCarga(`/api/empleados/${id}/legajo`)
  const { datos: req, recargar: recReq } = useCarga(`/api/empleados/${id}/requisitos`)
  const [tab, setTab] = useState('datos')
  const esRrhh = ['rrhh', 'admin'].includes(usuario.rol)
  if (!datos) return <Cargando datos={datos} error={error} />
  const e = datos.empleado
  return (
    <div>
      <Encabezado titulo={e.nombre_completo} sub={`Legajo ${e.legajo} · ${e.puesto || 'sin puesto'} · ${e.sucursal} · ingreso ${fecha(e.fecha_ingreso)}`}>
        {!e.activo && <Pill v="rechazada" />}<Link className="btn" to="/personas">Volver</Link>
      </Encabezado>
      <Tabs actual={tab} onChange={setTab} tabs={[['datos', 'Datos'], ['docs', 'Documentación'], ['puesto', 'Puesto y carrera'], ['nov', 'Novedades'],
        ['vac', 'Vacaciones'], ['rec', 'Recibos'], ['des', 'Desempeño'], ['egreso', 'Egreso'], ['hist', 'Historial']]} />
      {tab === 'datos' && <div className="card">{esRrhh ? <FormEmpleado inicial={e} onGuardado={recargar} /> :
        <Tabla filas={Object.entries(e).filter(([, v]) => typeof v !== 'object').map(([k, v]) => ({ k, v: String(v ?? '') }))} cols={[{ t: 'Campo', k: 'k' }, { t: 'Valor', k: 'v' }]} />}
        {esRrhh && <NuevoUsuario empleado={e} />}</div>}
      {tab === 'docs' && <div className="card">
        {req && <><h2>Requisitos de ingreso {req.completo ? <Pill v="ok" /> : <Pill v="pendiente" />}</h2>
          <Tabla filas={req.requisitos} cols={[{ t: 'Documento', k: 'titulo' }, { t: 'Obligatorio', r: (r) => r.obligatorio ? 'sí' : 'no' },
            { t: 'Estado', r: (r) => r.presentado ? <Pill v="ok" /> : <Pill v={r.obligatorio ? 'pendiente' : 'gray'} /> }]} /></>}
        <h2 style={{ marginTop: 18 }}>Legajo escaneado</h2>
        <Tabla filas={datos.documentos} cols={[{ t: 'Tipo', k: 'categoria' }, { t: 'Título', k: 'titulo' }, { t: 'Vence', k: 'vence', r: (d) => fecha(d.vence) },
          { t: '', r: (d) => <Accion onClick={() => api.descargar(`/api/empleados/documentos/${d.id}`)}>Ver</Accion> }]} vacio="Sin documentos" />
        {esRrhh && <SubirDoc eid={id} requisitos={req?.requisitos || []} onListo={() => { recargar(); recReq() }} />}
      </div>}
      {tab === 'docs' && ['rrhh', 'admin', 'gerente', 'direccion'].includes(usuario.rol) && <Checklist clave={e.activo ? 'ingreso' : 'egreso'} refId={id} />}
      {tab === 'puesto' && <div className="card">{datos.puesto ? <>
        <h2>{datos.puesto.nombre} <span className="muted small">· {datos.puesto.area} · nivel {datos.puesto.nivel}</span></h2>
        {[['Objetivo del puesto', 'objetivo'], ['Tareas', 'tareas'], ['Procedimientos', 'procedimientos'], ['Competencias', 'competencias']].map(([t, k]) =>
          <div key={k} style={{ marginBottom: 12 }}><h3>{t}</h3><div style={{ whiteSpace: 'pre-wrap' }}>{datos.puesto[k] || <span className="muted">Sin definir</span>}</div></div>)}
        <h3>Plan de carrera</h3><p>Próximo puesto: <b>{datos.puesto.siguiente || '—'}</b><br /><span className="muted">{datos.puesto.requisitos_ascenso}</span></p>
      </> : <div className="muted">Sin puesto asignado</div>}</div>}
      {tab === 'nov' && <div className="card"><Tabla filas={datos.novedades} cols={[{ t: 'Tipo', k: 'tipo_nombre' }, { t: 'Fecha', k: 'fecha', r: (n) => fecha(n.fecha) },
        { t: 'Hasta', k: 'fecha_hasta', r: (n) => fecha(n.fecha_hasta) }, { t: 'Cant.', k: 'cantidad', n: true }, { t: 'Importe', r: (n) => Number(n.importe) ? pesos(n.importe) : '', n: true },
        { t: 'Origen', k: 'origen' }, { t: 'Estado', k: 'estado', r: (n) => <Pill v={n.estado} /> }]} /></div>}
      {tab === 'vac' && <div className="grid g2">{datos.vacaciones.map((v) => <div key={v.anio} className="card"><h2>{v.anio}</h2>
        <p>Corresponden <b>{v.corresponden}</b> días · gozados {Number(v.gozados)} · solicitados {Number(v.solicitados)} · saldo <b>{Number(v.saldo)}</b></p>
        <p className="small muted">{v.regla}</p></div>)}</div>}
      {tab === 'rec' && <div className="card"><Tabla filas={datos.recibos} cols={[{ t: 'Período', k: 'periodo' }, { t: 'Tipo', k: 'tipo' },
        { t: 'Liquidación', k: 'estado', r: (r) => <Pill v={r.estado} /> }, { t: 'Neto', k: 'neto', r: (r) => pesos(r.neto), n: true }, { t: 'Firma', r: (r) => <Pill v={r.conformidad || 'pendiente'} /> },
        { t: '', r: (r) => <Accion onClick={() => api.descargar(`/api/liquidaciones/recibos/${r.id}/pdf`)}>PDF</Accion> }]} /></div>}
      {tab === 'des' && <div className="card"><h2>Evaluaciones</h2>
        <Tabla filas={datos.evaluaciones} cols={[{ t: 'Período', k: 'periodo' }, { t: 'Puntajes', r: (v) => Object.entries(v.puntajes).map(([k, p]) => `${k}: ${p}`).join(' · ') },
          { t: 'Fortalezas', k: 'fortalezas' }, { t: 'A mejorar', k: 'a_mejorar' }, { t: 'Ascenso', r: (v) => v.listo_para_ascenso ? 'listo' : '—' }]} vacio="Sin evaluaciones" />
        {['jefe', 'gerente', 'rrhh', 'admin'].includes(usuario.rol) && <><h3 style={{ marginTop: 16 }}>Nueva evaluación</h3>
          <Formulario inicial={{ periodo: String(new Date().getFullYear()), puntajes: '' }} textoBoton="Registrar evaluación"
            onGuardar={async (v) => { await api.post(`/api/empleados/${id}/evaluaciones`, { ...v, puntajes: Object.fromEntries((v.puntajes || '').split(',').filter(Boolean).map((x) => { const [k, p] = x.split(':'); return [k.trim(), Number(p)] })) }); recargar() }}
            campos={[{ k: 'periodo', t: 'Período' }, { k: 'puntajes', t: 'Puntajes (competencia: 1-5, separadas por coma)' },
              { k: 'fortalezas', t: 'Fortalezas', tipo: 'textarea' }, { k: 'a_mejorar', t: 'A mejorar', tipo: 'textarea' },
              { k: 'plan_desarrollo', t: 'Plan de desarrollo', tipo: 'textarea' }, { k: 'listo_para_ascenso', t: 'Listo para el próximo puesto', tipo: 'checkbox' }]} /></>}
      </div>}
      {tab === 'egreso' && <Egreso eid={id} usuario={usuario} onListo={recargar} />}
      {tab === 'hist' && <div className="card"><Tabla filas={datos.historial} cols={[{ t: 'Fecha', k: 'ts', r: (h) => fechaHora(h.ts) }, { t: 'Acción', k: 'accion' },
        { t: 'Usuario', k: 'usuario_id' }, { t: 'Cambio', r: (h) => <code className="small">{JSON.stringify(h.despues)?.slice(0, 160)}</code> }]} vacio="Sin cambios registrados" /></div>}
    </div>
  )
}

function SubirDoc({ eid, requisitos, onListo }) {
  const [f, setF] = useState({ categoria: requisitos[0]?.codigo || 'OTRO', titulo: '', vence: '' })
  const [archivo, setArchivo] = useState(null)
  return (
    <div style={{ marginTop: 14 }}><h3>Escanear / subir documento</h3>
      <div className="grid g4">
        <Selector label="Tipo" value={f.categoria} opciones={[...requisitos.map((r) => [r.codigo, r.titulo]), ['OTRO', 'Otro']]} onChange={(e) => setF({ ...f, categoria: e.target.value })} />
        <label>Título<input value={f.titulo} onChange={(e) => setF({ ...f, titulo: e.target.value })} /></label>
        <label>Vence (opcional)<input type="date" value={f.vence} onChange={(e) => setF({ ...f, vence: e.target.value })} /></label>
        <label>Archivo o foto<input type="file" accept="application/pdf,image/*" capture="environment" onChange={(e) => setArchivo(e.target.files[0])} /></label>
      </div>
      <Accion className="btn primary" onClick={async () => {
        const fd = new FormData(); fd.append('archivo', archivo); fd.append('categoria', f.categoria); fd.append('titulo', f.titulo || f.categoria)
        if (f.vence) fd.append('vence', f.vence)
        await api.subir(`/api/empleados/${eid}/documentos`, fd); onListo()
      }}>Guardar en el legajo</Accion>
    </div>
  )
}

function NuevoUsuario({ empleado }) {
  const [r, setR] = useState(null)
  const [rol, setRol] = useState('empleado')
  return <div style={{ marginTop: 16 }}><h3>Acceso a la app</h3><div className="row">
    <select value={rol} onChange={(e) => setRol(e.target.value)} style={{ width: 160 }}>{['empleado', 'jefe', 'gerente', 'rrhh', 'contable'].map((x) => <option key={x}>{x}</option>)}</select>
    <Accion onClick={async () => setR(await api.post('/api/usuarios', { email: empleado.email, rol, empleado_id: empleado.id }))}>Crear usuario con su email</Accion></div>
    {r && <div className="alert good">Clave inicial: <b>{r.clave_inicial}</b> — {r.aviso}</div>}</div>
}

function Egreso({ eid, usuario, onListo }) {
  const [f, setF] = useState({ fecha_egreso: hoy(), motivo: 'despido_sin_causa', preaviso_otorgado: false })
  const [r, setR] = useState(null)
  return (
    <div className="card"><h2>Egreso y liquidación final</h2>
      <p className="muted">Con la fecha de egreso el sistema calcula indemnización (art. 245, con criterio Vizzoti), preaviso, integración, vacaciones no gozadas y SAC proporcional, con la información del legajo y los recibos.</p>
      <div className="grid g4">
        <label>Fecha de egreso<input type="date" value={f.fecha_egreso} onChange={(e) => setF({ ...f, fecha_egreso: e.target.value })} /></label>
        <Selector label="Motivo" value={f.motivo} opciones={[['despido_sin_causa', 'Despido sin causa'], ['renuncia', 'Renuncia']]} onChange={(e) => setF({ ...f, motivo: e.target.value })} />
        <label><input type="checkbox" style={{ width: 'auto' }} checked={f.preaviso_otorgado} onChange={(e) => setF({ ...f, preaviso_otorgado: e.target.checked })} /> Preaviso otorgado</label>
      </div>
      <div className="row"><Accion className="btn primary" onClick={async () => setR(await api.post(`/api/empleados/${eid}/egreso`, f))}>Calcular</Accion>
        {r && ['rrhh', 'admin'].includes(usuario.rol) && <Accion className="btn danger" confirmar="Se registra el egreso y se da de baja el legajo. ¿Confirma?"
          onClick={async () => { setR(await api.post(`/api/empleados/${eid}/egreso`, { ...f, registrar: true })); onListo() }}>Registrar egreso</Accion>}</div>
      {r && <div style={{ marginTop: 14 }}>
        {r.advertencias.map((a) => <div key={a} className="alert">{a}</div>)}
        <p>Base art. 245: <b>{pesos(r.base_245)}</b> · Remuneración mensual: {pesos(r.remuneracion_mensual)}</p>
        <Tabla filas={r.lineas} cols={[{ t: 'Concepto', k: 'descripcion' }, { t: 'Cant.', r: (l) => `${l.cantidad} ${l.unidad}` }, { t: 'Base legal', k: 'fuente' },
          { t: 'Importe', k: 'importe', r: (l) => pesos(l.importe), n: true }]} />
        <p style={{ textAlign: 'right' }}>Remunerativo {pesos(r.total_remunerativo)} · No remunerativo {pesos(r.total_no_remunerativo)} · <b>Total bruto {pesos(r.total_bruto)}</b></p>
      </div>}
    </div>
  )
}
