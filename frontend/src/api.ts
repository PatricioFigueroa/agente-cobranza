export type EstadoDeuda = 'al_dia' | 'morosa' | 'en_juicio' | 'concursal' | 'pagada'
export type Canal = 'llamada' | 'visita' | 'sms' | 'email' | 'whatsapp'
export type EstadoPromesa = 'vigente' | 'cumplida' | 'incumplida' | 'reemplazada'
export type Rol = 'deudor' | 'agente' | 'sistema'
export type TipoAccion = 'consulta' | 'link_pago' | 'promesa' | 'derivacion' | 'bloqueo_guardrail'

export interface Salud {
  ok: true
  llm: 'claude' | 'guionado'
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

interface BloqueoGestion {
  codigo: string
  motivo: string
}

export class ErrorApi extends Error {
  readonly estado: number
  readonly bloqueo: BloqueoGestion | undefined

  constructor(estado: number, bloqueo?: BloqueoGestion) {
    super(bloqueo?.motivo ?? 'La API respondió con un error.')
    this.estado = estado
    this.bloqueo = bloqueo
  }
}

const base = (import.meta.env.VITE_API_URL ?? '').replace(/\/+$/, '')

async function solicitar<T>(ruta: string, opciones?: RequestInit): Promise<T> {
  const respuesta = await fetch(base + ruta, opciones)
  if (!respuesta.ok) {
    if (respuesta.status === 409) {
      const cuerpo = await respuesta.json().catch(() => null) as { detail?: Partial<BloqueoGestion> } | null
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

export const api = {
  salud: () => solicitar<Salud>('/api/health'),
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
