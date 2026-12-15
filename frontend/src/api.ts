import { crearApiDemo } from './demo'
import { ErrorApi } from './error-api'

export { ErrorApi } from './error-api'

export type EstadoDeuda = 'al_dia' | 'morosa' | 'en_juicio' | 'concursal' | 'pagada'
export type Canal = 'llamada' | 'visita' | 'sms' | 'email' | 'whatsapp'
export type EstadoPromesa = 'vigente' | 'cumplida' | 'incumplida' | 'reemplazada'
export type Rol = 'deudor' | 'agente' | 'sistema'
export type TipoAccion = 'consulta' | 'link_pago' | 'promesa' | 'derivacion' | 'bloqueo_guardrail'

export interface Salud {
  ok: true
  llm: 'claude' | 'guionado'
}

export type RolAcceso = 'operador' | 'lectura'

export interface Sesion {
  rol: RolAcceso
  autenticacion_requerida: boolean
}

export interface IndicadoresCartera {
  total_deudores: number
  saldo_total: number
  deudores_por_estado: Record<EstadoDeuda, number>
  derivadas: number
  promesas_vigentes: number
  gestiones: number
}

export interface ResumenCartera extends IndicadoresCartera {
  informes_disponibles: boolean
}

export interface Informe {
  id: string
  estado: 'pendiente' | 'completado' | 'fallido'
  resumen: IndicadoresCartera | null
}

export interface DeudorResumen {
  id: number
  nombre: string
  rut: string
  saldo_total: number
  dias_mora_max: number
  estado: EstadoDeuda
}

export interface DeudorDetalle extends DeudorResumen {
  telefono: string
  derivada: boolean
  deudas: Deuda[]
  gestiones: Gestion[]
  promesas: Promesa[]
  links: LinkPago[]
}

export interface Deuda {
  id: number
  acreedor: string
  producto: string
  monto_original: number
  saldo: number
  cuota_minima: number
  vencimiento: string
  dias_mora: number
  estado: EstadoDeuda
}

export interface Gestion {
  id: number
  canal: Canal
  creada_en: string
  resultado: string
}

export interface Promesa {
  id: number
  deuda_id: number
  monto: number
  fecha_compromiso: string
  estado: EstadoPromesa
}

export interface LinkPago {
  id: number
  deuda_id: number
  monto: number
  url: string
  creado_en: string
}

export interface Mensaje {
  id: number
  rol: Rol
  texto: string
  acciones?: Accion[]
  creado_en: string
}

export interface Accion {
  tipo: TipoAccion
  detalle: string
}

export interface ResultadoTurno {
  respuesta: Mensaje
  acciones: Accion[]
  derivado: boolean
}

let token = ''

export function guardarToken(valor: string) {
  token = valor.trim()
}

async function solicitar<T>(ruta: string, opciones?: RequestInit): Promise<T> {
  const base = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '')
  const headers = new Headers(opciones?.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const respuesta = await fetch(base + ruta, { ...opciones, headers })
  if (!respuesta.ok) {
    if (respuesta.status === 409) {
      const cuerpo = await respuesta.json().catch(() => null) as { detail?: { codigo?: unknown; motivo?: unknown } } | null
      const detalle = cuerpo?.detail
      if (typeof detalle?.codigo === 'string' && typeof detalle.motivo === 'string') {
        throw new ErrorApi(409, { codigo: detalle.codigo, motivo: detalle.motivo })
      }
    }
    throw new ErrorApi(respuesta.status)
  }
  return respuesta.json() as Promise<T>
}

function enviar<T>(ruta: string, cuerpo: { canal: Canal } | { texto: string }) {
  return solicitar<T>(ruta, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cuerpo),
  })
}

const apiHttp = {
  salud: () => solicitar<Salud>('/api/health'),
  sesion: () => solicitar<Sesion>('/api/sesion'),
  resumen: () => solicitar<ResumenCartera>('/api/cartera/resumen'),
  crearInforme: () => solicitar<Informe>('/api/cartera/informes', { method: 'POST' }),
  informe: (id: string, signal?: AbortSignal) =>
    solicitar<Informe>(`/api/cartera/informes/${encodeURIComponent(id)}`, { signal }),
  listarDeudores: (estado?: EstadoDeuda, signal?: AbortSignal) => {
    const query = estado ? '?' + new URLSearchParams({ estado }) : ''
    return solicitar<DeudorResumen[]>('/api/deudores' + query, { signal })
  },
  detalle: (id: number, signal?: AbortSignal) =>
    solicitar<DeudorDetalle>(`/api/deudores/${id}`, { signal }),
  registrarGestion: (id: number, canal: Canal) =>
    enviar<Gestion>(`/api/deudores/${id}/gestiones`, { canal }),
  conversacion: (id: number) => solicitar<Mensaje[]>(`/api/deudores/${id}/conversacion`),
  enviarMensaje: (id: number, texto: string) =>
    enviar<ResultadoTurno>(`/api/deudores/${id}/conversacion`, { texto }),
}

export const esDemo = import.meta.env.MODE === 'demo'
const demo = import.meta.env.MODE === 'demo' ? crearApiDemo() : undefined
export const api: typeof apiHttp = import.meta.env.MODE === 'demo' ? demo! : apiHttp

export function elegirRolDemo(rol: RolAcceso) {
  demo?.elegirRol(rol)
}
