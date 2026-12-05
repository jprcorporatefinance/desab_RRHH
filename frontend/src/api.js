// Cliente de la API. El token vive en sessionStorage (se borra al cerrar el navegador).
const guardar = (k, v) => { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v) } catch {} }
const leer = (k) => { try { return sessionStorage.getItem(k) } catch { return null } }

export function deviceId() {
  try {
    let id = localStorage.getItem('rrhh_device')
    if (!id) { id = crypto.randomUUID(); localStorage.setItem('rrhh_device', id) }
    return id
  } catch { return 'sin-almacenamiento' }
}

export const sesion = {
  get token() { return leer('rrhh_token') },
  set token(t) { guardar('rrhh_token', t) },
  get usuario() { const u = leer('rrhh_usuario'); return u ? JSON.parse(u) : null },
  set usuario(u) { guardar('rrhh_usuario', u ? JSON.stringify(u) : null) },
  salir() { guardar('rrhh_token', null); guardar('rrhh_usuario', null); location.href = '/' },
}

async function pedir(metodo, ruta, cuerpo, { formData, crudo } = {}) {
  const headers = {}
  if (sesion.token) headers.Authorization = `Bearer ${sesion.token}`
  if (cuerpo && !formData) headers['Content-Type'] = 'application/json'
  const r = await fetch(ruta, { method: metodo, headers, body: formData ? cuerpo : cuerpo ? JSON.stringify(cuerpo) : undefined })
  if (r.status === 401 && sesion.token && !ruta.includes('/auth/')) { sesion.salir(); return }
  if (crudo) { if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText); return r }
  const datos = r.headers.get('content-type')?.includes('json') ? await r.json() : await r.text()
  if (!r.ok) throw new Error(typeof datos === 'object' ? (Array.isArray(datos.detail) ? datos.detail.map(d => d.msg).join(', ') : datos.detail) : datos)
  return datos
}

export const api = {
  get: (r) => pedir('GET', r),
  post: (r, c) => pedir('POST', r, c || {}),
  put: (r, c) => pedir('PUT', r, c),
  del: (r) => pedir('DELETE', r),
  subir: (r, fd) => pedir('POST', r, fd, { formData: true }),
  async descargar(ruta, nombre) {
    const r = await pedir('GET', ruta, null, { crudo: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    if (nombre) { const a = document.createElement('a'); a.href = url; a.download = nombre; a.click() }
    else window.open(url, '_blank')
    setTimeout(() => URL.revokeObjectURL(url), 60000)
    return r
  },
}

export const pesos = (v) => v == null || v === '' ? '—' : Number(v).toLocaleString('es-AR', { style: 'currency', currency: 'ARS', maximumFractionDigits: 2 })
export const hoy = () => new Date().toISOString().slice(0, 10)
export const periodoActual = () => new Date().toISOString().slice(0, 7)
export const fecha = (iso) => iso ? new Date(iso.length === 10 ? iso + 'T12:00:00' : iso).toLocaleDateString('es-AR') : '—'
export const fechaHora = (iso) => iso ? new Date(iso).toLocaleString('es-AR', { dateStyle: 'short', timeStyle: 'short' }) : '—'
