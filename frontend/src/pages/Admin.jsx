import { useState } from 'react'
import { api, fecha, fechaHora, pesos } from '../api'
import { Accion, Cargando, Encabezado, Pill, Tabla, Tabs, useCarga } from '../components/ui'

export function Contabilidad({ usuario }) {
  const { datos, error, recargar } = useCarga('/api/clarion/propuestas')
  const { datos: est } = useCarga(['rrhh', 'direccion', 'admin'].includes(usuario.rol) ? '/api/integraciones/estado' : null)
  const [sel, setSel] = useState(null)
  const [totp, setTotp] = useState('')
  const [ref, setRef] = useState('')
  const p = (datos || []).find((x) => x.id === sel)
  return (
    <div>
      <Encabezado titulo="Clarion y contabilidad" sub="Todo lo que se registra en Clarion: propuesta → aprobación contable → registración por Sistemas" />
      {est && <div className="grid g2">
        <div className="card"><h3>Clarion</h3>{est.clarion.configurado ? (est.clarion.conectado ? <Pill v="ok" /> : <Pill v="rechazada" />) : <Pill v="pendiente" />}
          <p className="small muted">{est.clarion.configurado ? (est.clarion.error || `Conectado (sólo lectura) · ${est.clarion.version}`) : 'Falta CLARION_DSN'}</p>
          {['rrhh', 'admin'].includes(usuario.rol) && <Accion onClick={async () => alert(JSON.stringify(await api.post('/api/integraciones/clarion/sucursales')))}>Traer sucursales de Clarion</Accion>}</div>
        <div className="card"><h3>ARCA</h3><Pill v={est.arca.configurada ? 'ok' : 'pendiente'} /><p className="small muted">Modo: {est.arca.modo}. Servicios previstos: {est.arca.servicios.join(', ')}.</p></div></div>}
      <Cargando datos={datos} error={error} />
      <div className="card"><Tabla filas={datos} onFila={(x) => setSel(x.id)} cols={[{ t: '#', k: 'id' }, { t: 'Tipo', k: 'tipo' }, { t: 'Descripción', k: 'descripcion' },
        { t: 'Fecha', k: 'fecha', r: (x) => fecha(x.fecha) }, { t: 'Debe', k: 'total_debe', r: (x) => pesos(x.total_debe), n: true }, { t: 'Balancea', r: (x) => x.balancea ? 'sí' : <Pill v="rechazada" /> },
        { t: 'Estado', k: 'estado', r: (x) => <Pill v={x.estado} /> }, { t: 'N° Clarion', k: 'referencia_clarion' }]} vacio="Sin propuestas" /></div>
      {p && <div className="card"><h2>{p.descripcion}</h2>
        {p.avisos.map((a) => <div key={a} className="alert">{a}</div>)}
        <Tabla filas={p.lineas} cols={[{ t: 'Cuenta', k: 'cuenta' }, { t: 'Detalle', k: 'detalle' }, { t: 'Debe', r: (l) => Number(l.debe) ? pesos(l.debe) : '', n: true },
          { t: 'Haber', r: (l) => Number(l.haber) ? pesos(l.haber) : '', n: true }]} />
        <p className="small muted">Huella: {p.sha256.slice(0, 16)}… {p.observacion}</p>
        <div className="row">
          {p.estado === 'propuesta' && ['contable', 'admin'].includes(usuario.rol) && <>
            {usuario.totp_activo && <input placeholder="Código 2FA" value={totp} onChange={(e) => setTotp(e.target.value)} style={{ width: 130 }} />}
            <Accion className="btn primary" onClick={async () => { await api.post(`/api/clarion/propuestas/${p.id}/decidir`, { aprobar: true, totp }); recargar() }}>Aprobar para registrar</Accion>
            <Accion className="btn danger" onClick={async () => { await api.post(`/api/clarion/propuestas/${p.id}/decidir`, { aprobar: false, totp, observacion: window.prompt('Observación') || '' }); recargar() }}>Rechazar</Accion></>}
          {['aprobada', 'registrada'].includes(p.estado) && ['contable', 'admin'].includes(usuario.rol) &&
            <Accion onClick={() => api.descargar(`/api/clarion/propuestas/${p.id}/archivo`, `clarion_${p.id}.csv`)}>Archivo de importación</Accion>}
          {p.estado === 'aprobada' && usuario.rol === 'admin' && <>
            <Accion onClick={async () => { await api.post(`/api/clarion/propuestas/${p.id}/registrar`, {}); recargar() }}>Registrar automáticamente</Accion>
            <input placeholder="N° de asiento en Clarion" value={ref} onChange={(e) => setRef(e.target.value)} style={{ width: 200 }} />
            <Accion className="btn primary" disabled={!ref} onClick={async () => { await api.post(`/api/clarion/propuestas/${p.id}/registrar`, { referencia_clarion: ref }); recargar() }}>Informar registración</Accion></>}
        </div></div>}
    </div>
  )
}

export function Parametros({ usuario }) {
  const { datos, error, recargar } = useCarga('/api/parametros')
  const [tab, setTab] = useState('params')
  const [sel, setSel] = useState(null)
  const [texto, setTexto] = useState('')
  const [msg, setMsg] = useState(null)
  const anio = new Date().getFullYear()
  const { datos: fer } = useCarga(tab === 'feriados' ? `/api/feriados?anio=${anio}` : null)
  const p = (datos || []).find((x) => x.clave === sel)
  const edita = ['rrhh', 'admin'].includes(usuario.rol)
  return (
    <div>
      <Encabezado titulo="Parámetros" sub="Porcentajes legales, escalas de Ganancias, feriados, cuentas contables, bancos, reglas de asistencia. Todo cambio queda auditado." />
      <Tabs actual={tab} onChange={setTab} tabs={[['params', 'Parámetros'], ['feriados', `Feriados ${anio}`]]} />
      {tab === 'params' && <div className="grid g2">
        <div className="card"><Cargando datos={datos} error={error} />
          <Tabla filas={datos} onFila={(x) => { setSel(x.clave); setTexto(JSON.stringify(x.valor, null, 2)); setMsg(null) }} cols={[{ t: 'Parámetro', k: 'clave' }, { t: 'Descripción', k: 'descripcion' },
            { t: 'Actualizado', k: 'actualizado', r: (x) => fechaHora(x.actualizado) }]} /></div>
        <div className="card">{p ? <><h2>{p.clave}</h2><p className="muted small">{p.descripcion}</p>
          <textarea style={{ minHeight: 420 }} value={texto} readOnly={!edita} onChange={(e) => setTexto(e.target.value)} />
          {msg && <div className={`alert ${msg.ok ? 'good' : 'bad'}`}>{msg.t}</div>}
          {edita && p.valor && Array.isArray(p.valor.vigencias) && <div className="row" style={{ margin: '6px 0' }}>
            <button className="btn" onClick={() => {
              let v; try { v = JSON.parse(texto) } catch (e) { setMsg({ t: 'JSON inválido: ' + e.message }); return }
              const ult = [...v.vigencias].sort((a, b) => String(a.desde).localeCompare(String(b.desde))).at(-1)
              const desde = window.prompt('Vigente desde (AAAA-MM):', new Date().toISOString().slice(0, 7))
              if (!desde) return
              const norma = window.prompt('Norma que lo establece (resolución, decreto, ley):', '') || ''
              v.vigencias.push({ desde, norma, valor: JSON.parse(JSON.stringify(ult.valor)) })
              setTexto(JSON.stringify(v, null, 2)); setMsg({ ok: true, t: `Vigencia ${desde} agregada (copia de la anterior): editá los valores y guardá.` })
            }}>Agregar vigencia</button>
            <span className="muted small">Cada liquidación usa la última vigencia con «desde» igual o anterior a su período.</span></div>}
          {edita && <Accion className="btn primary" onClick={async () => {
            let valor; try { valor = JSON.parse(texto) } catch (e) { setMsg({ t: 'JSON inválido: ' + e.message }); return }
            await api.put(`/api/parametros/${p.clave}`, { valor }); setMsg({ ok: true, t: 'Guardado' }); recargar()
          }}>Guardar</Accion>}</> : <div className="muted">Elija un parámetro</div>}</div></div>}
      {tab === 'feriados' && <div className="card"><p className="muted">Calculados por ley (inamovibles, trasladables y los que dependen de Pascua) más los ajustes del parámetro feriados_ajustes (decretos, provinciales, locales y de convenio).</p>
        <Tabla filas={fer} cols={[{ t: 'Fecha', r: (f) => new Date(f.fecha + 'T12:00').toLocaleDateString('es-AR', { weekday: 'short', day: 'numeric', month: 'long' }) },
          { t: 'Feriado', k: 'nombre' }, { t: 'Tipo', k: 'tipo' }, { t: 'Alcance', k: 'alcance' }]} /></div>}
    </div>
  )
}

export function Auditoria() {
  const { datos, error } = useCarga('/api/auditoria?limite=500')
  return (
    <div>
      <Encabezado titulo="Auditoría" sub="Cada acción queda registrada y encadenada: si alguien altera un registro, la cadena se rompe y se ve acá." />
      <Cargando datos={datos} error={error} />
      {datos && <div className={`alert ${datos.integridad_ok ? 'good' : 'bad'}`}>{datos.integridad_ok ? 'Integridad verificada: ningún registro fue alterado.' : `Registro alterado a partir del #${datos.primer_registro_alterado}`}</div>}
      <div className="card"><Tabla filas={datos?.registros} cols={[{ t: '#', k: 'id' }, { t: 'Fecha', k: 'ts', r: (a) => fechaHora(a.ts) }, { t: 'Usuario', k: 'usuario_id' },
        { t: 'Acción', k: 'accion' }, { t: 'Entidad', r: (a) => `${a.entidad} ${a.entidad_id}` }, { t: 'IP', k: 'ip' }]} /></div>
    </div>
  )
}

const ROLES = [['empleado', 'Empleado'], ['jefe', 'Jefe'], ['gerente', 'Gerente'], ['rrhh', 'RRHH'], ['contable', 'Contable'],
  ['direccion', 'Dirección'], ['admin', 'Administrador'], ['kiosco', 'Kiosco (tablet QR)']]

export function Usuarios({ usuario }) {
  const { datos, error, recargar } = useCarga('/api/usuarios')
  const [clave, setClave] = useState(null)
  const [nuevo, setNuevo] = useState({ email: '', nombre: '', rol: 'empleado', vence: '' })
  const esAdmin = usuario.rol === 'admin'
  const cambiar = async (x, cambio) => { await api.put(`/api/usuarios/${x.id}`, cambio); recargar() }
  return (
    <div>
      <Encabezado titulo="Usuarios" sub="Quién entra, con qué rol y hasta cuándo. Las claves provisorias se entregan en forma personal y se cambian al primer ingreso." />
      {clave && <div className="alert good">Clave provisoria de <strong>{clave.usuario}</strong>: <code>{clave.clave}</code> (entregarla en persona; no se vuelve a mostrar).</div>}
      <div className="card"><h2>Nuevo usuario</h2>
        <div className="grid g4">
          <label>Usuario o email<input value={nuevo.email} onChange={(e) => setNuevo({ ...nuevo, email: e.target.value })} /></label>
          <label>Nombre (si no tiene legajo)<input value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} /></label>
          <label>Rol<select value={nuevo.rol} onChange={(e) => setNuevo({ ...nuevo, rol: e.target.value })}>{ROLES.filter(([r]) => esAdmin || !['admin', 'direccion'].includes(r)).map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
          <label>Acceso hasta (opcional)<input type="date" value={nuevo.vence} onChange={(e) => setNuevo({ ...nuevo, vence: e.target.value })} /></label>
        </div>
        <Accion className="btn primary" onClick={async () => {
          const r = await api.post('/api/usuarios', { ...nuevo, vence: nuevo.vence || null })
          setClave({ usuario: nuevo.email, clave: r.clave_inicial }); setNuevo({ email: '', nombre: '', rol: 'empleado', vence: '' }); recargar()
        }}>Crear</Accion>
        <p className="muted small">Para vincular el usuario a un legajo, crealo desde la ficha de la persona (Personas y legajos).</p>
      </div>
      <div className="card"><Cargando datos={datos} error={error} />
        <Tabla filas={datos} cols={[{ t: 'Usuario', k: 'usuario' }, { t: 'Nombre', k: 'nombre' }, { t: 'Legajo', k: 'legajo' },
          { t: 'Rol', k: 'rol', r: (x) => <select style={{ minWidth: 140 }} value={x.rol} disabled={!esAdmin && ['admin', 'direccion'].includes(x.rol)} onChange={(e) => cambiar(x, { rol: e.target.value })}>
            {ROLES.filter(([r]) => esAdmin || !['admin', 'direccion'].includes(r) || r === x.rol).map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select> },
          { t: 'Acceso hasta', k: 'vence', r: (x) => x.vence ? fecha(x.vence) : '—' },
          { t: 'Estado', k: 'activo', r: (x) => <Pill v={x.activo ? (x.debe_cambiar_clave ? 'pendiente' : 'ok') : 'anulada'} /> },
          { t: '2º factor', k: 'totp_activo', r: (x) => x.totp_activo ? 'sí' : 'no' },
          { t: 'Acciones', r: (x) => <span className="row" style={{ flexWrap: 'nowrap' }}>
            <Accion onClick={() => cambiar(x, { activo: !x.activo })}>{x.activo ? 'Desactivar' : 'Activar'}</Accion>
            <Accion confirmar={`¿Generar una clave provisoria nueva para ${x.usuario}? Se le borra también el segundo factor.`} onClick={async () => {
              const r = await api.post(`/api/usuarios/${x.id}/blanquear`); setClave({ usuario: x.usuario, clave: r.clave_inicial }) }}>Blanquear clave</Accion>
            <Accion onClick={async () => { const v = window.prompt('Acceso hasta (AAAA-MM-DD). Vacío = sin vencimiento:', x.vence || ''); if (v === null) return
              await cambiar(x, v ? { vence: v } : { quitar_vencimiento: true }) }}>Vencimiento</Accion></span> }]} /></div>
    </div>
  )
}
