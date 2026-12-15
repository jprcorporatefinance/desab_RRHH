import { useEffect, useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import { api, sesion } from './api'
import Login, { CambiarClave, SegundoFactor } from './pages/Login'
import Fichar, { Kiosco } from './pages/Fichar'
import { MisNovedades, MisRecibos, MisObjetivos, Verificar } from './pages/Empleado'
import Tablero from './pages/Tablero'
import Recorrido from './pages/Recorrido'
import Presupuesto from './pages/Presupuesto'
import { Personas, Legajo } from './pages/Personas'
import { Asistencia, Aprobaciones, Vacaciones } from './pages/Asistencia'
import { Liquidaciones, LiquidacionDetalle } from './pages/Liquidaciones'
import { Convenios, Puestos } from './pages/Convenios'
import Desempeno from './pages/Desempeno'
import { Reuniones, ReunionDetalle } from './pages/Reuniones'
import { Contabilidad, Parametros, Auditoria, Usuarios } from './pages/Admin'
import { Muro, Organigrama } from './pages/Comunidad'

const MENU = [
  { g: 'Mi espacio', items: [['/fichar', 'Fichar', 'all'], ['/mis-novedades', 'Mis novedades', 'all'], ['/mis-recibos', 'Mis recibos', 'all'],
    ['/mis-objetivos', 'Mis objetivos', 'all'], ['/reuniones', 'Reuniones', 'all']] },
  { g: 'Comunidad', items: [['/muro', 'Muro', 'all'], ['/organigrama', 'Organigrama', 'all']] },
  { g: 'Gestión', items: [['/recorrido', 'El mes de sueldos', 'gerente,rrhh,direccion,contable'], ['/presupuesto', 'Presupuesto de personal', 'gerente,rrhh,direccion'], ['/tablero', 'Tablero en vivo', 'jefe,gerente,rrhh,direccion'], ['/aprobaciones', 'Aprobaciones', 'jefe,gerente,rrhh'],
    ['/asistencia', 'Asistencia', 'jefe,gerente,rrhh,direccion'], ['/vacaciones', 'Vacaciones', 'jefe,gerente,rrhh,direccion'],
    ['/personas', 'Personas y legajos', 'jefe,gerente,rrhh,direccion'], ['/desempeno', 'Desempeño', 'jefe,gerente,rrhh,direccion']] },
  { g: 'Liquidación', items: [['/liquidaciones', 'Liquidaciones', 'gerente,rrhh,direccion'], ['/convenios', 'Convenios y paritarias', 'rrhh'],
    ['/puestos', 'Puestos y carrera', 'rrhh,direccion'], ['/contabilidad', 'Clarion y contabilidad', 'contable,rrhh,direccion']] },
  { g: 'Sistema', items: [['/usuarios', 'Usuarios', 'rrhh'], ['/parametros', 'Parámetros', 'rrhh,direccion'], ['/auditoria', 'Auditoría', 'rrhh,direccion']] },
]

function permitido(roles, rol) { return roles === 'all' || rol === 'admin' || roles.split(',').includes(rol) }

function Layout({ usuario, children }) {
  // Las pantallas personales (fichar, mis recibos, mis novedades, mis objetivos) sólo tienen sentido con legajo:
  // un usuario sin legajo (consultor, administrador de sistemas) no las ve.
  const PERSONALES = ['/fichar', '/mis-novedades', '/mis-recibos', '/mis-objetivos']
  const items = MENU.map((s) => ({ ...s, items: s.items.filter(([to, , r]) => permitido(r, usuario.rol) && (usuario.empleado || !PERSONALES.includes(to))) }))
  const propios = items.flatMap((s) => s.items)
  return (
    <div className="app">
      <aside className="side">
        <div className="brand"><div className="brand-badge">RH</div><div>RRHH DESAB<div className="muted small">{usuario.nombre || usuario.empleado?.nombre || usuario.email}</div></div></div>
        <nav className="nav">
          {items.filter((s) => s.items.length).map((s) => (
            <div key={s.g}><div className="grupo">{s.g}</div>
              {s.items.map(([to, t]) => <NavLink key={to} to={to}>{t}</NavLink>)}</div>))}
          <div className="grupo">Cuenta</div>
          <NavLink to="/seguridad">Clave y segundo factor</NavLink>
          <a href="#" onClick={(e) => { e.preventDefault(); sesion.salir() }}>Salir</a>
        </nav>
      </aside>
      <main className="main">{children}</main>
      <nav className="bottomnav">{propios.slice(0, 6).map(([to, t]) => <NavLink key={to} to={to}>{t}</NavLink>)}</nav>
    </div>
  )
}

export default function App() {
  const [usuario, setUsuario] = useState(sesion.usuario)
  useEffect(() => {
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {})
    if (sesion.token) api.get('/api/auth/yo').then((u) => { sesion.usuario = u; setUsuario(u) }).catch(() => {})
  }, [])
  const publico = (
    <Routes>
      <Route path="/verificar/:codigo" element={<Verificar />} />
      <Route path="*" element={<Login onIngreso={setUsuario} />} />
    </Routes>
  )
  if (!usuario || !sesion.token) return <BrowserRouter>{publico}</BrowserRouter>
  if (usuario.rol === 'kiosco') return <BrowserRouter><Routes><Route path="*" element={<Kiosco usuario={usuario} />} /></Routes></BrowserRouter>
  if (usuario.debe_cambiar_clave) return <div className="login"><div className="card"><CambiarClave onListo={() => setUsuario({ ...usuario, debe_cambiar_clave: false })} /></div></div>
  if (usuario.mfa_requerido && !usuario.totp_activo) return <div className="login"><div className="card" style={{ maxWidth: 460 }}><SegundoFactor obligatorio onListo={(u) => setUsuario(u)} /></div></div>
  const inicio = ['direccion', 'rrhh', 'gerente', 'admin'].includes(usuario.rol) ? '/recorrido' : usuario.rol === 'contable' ? '/contabilidad' : usuario.empleado ? '/fichar' : '/muro'
  return (
    <BrowserRouter>
      <Layout usuario={usuario}>
        <Routes>
          <Route path="/" element={<Navigate to={inicio} />} />
          <Route path="/fichar" element={<Fichar />} />
          <Route path="/mis-novedades" element={<MisNovedades />} />
          <Route path="/mis-recibos" element={<MisRecibos />} />
          <Route path="/mis-objetivos" element={<MisObjetivos />} />
          <Route path="/recorrido" element={<Recorrido usuario={usuario} />} />
          <Route path="/presupuesto" element={<Presupuesto usuario={usuario} />} />
          <Route path="/tablero" element={<Tablero usuario={usuario} />} />
          <Route path="/aprobaciones" element={<Aprobaciones usuario={usuario} />} />
          <Route path="/asistencia" element={<Asistencia usuario={usuario} />} />
          <Route path="/vacaciones" element={<Vacaciones />} />
          <Route path="/personas" element={<Personas usuario={usuario} />} />
          <Route path="/personas/:id" element={<Legajo usuario={usuario} />} />
          <Route path="/desempeno" element={<Desempeno usuario={usuario} />} />
          <Route path="/liquidaciones" element={<Liquidaciones usuario={usuario} />} />
          <Route path="/liquidaciones/:id" element={<LiquidacionDetalle usuario={usuario} />} />
          <Route path="/convenios" element={<Convenios />} />
          <Route path="/puestos" element={<Puestos usuario={usuario} />} />
          <Route path="/contabilidad" element={<Contabilidad usuario={usuario} />} />
          <Route path="/reuniones" element={<Reuniones usuario={usuario} />} />
          <Route path="/reuniones/:id" element={<ReunionDetalle usuario={usuario} />} />
          <Route path="/parametros" element={<Parametros usuario={usuario} />} />
          <Route path="/auditoria" element={<Auditoria />} />
          <Route path="/usuarios" element={<Usuarios usuario={usuario} />} />
          <Route path="/muro" element={<Muro />} />
          <Route path="/organigrama" element={<Organigrama />} />
          <Route path="/seguridad" element={<div className="card" style={{ maxWidth: 520 }}><CambiarClave /><hr style={{ border: 0, borderTop: '1px solid var(--line)', margin: '18px 0' }} /><SegundoFactor onListo={setUsuario} /></div>} />
          <Route path="/verificar/:codigo" element={<Verificar />} />
          <Route path="*" element={<Navigate to={inicio} />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}
