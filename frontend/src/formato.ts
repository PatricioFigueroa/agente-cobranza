import type { Canal, EstadoDeuda, EstadoPromesa, Rol, TipoAccion } from './api'

const moneda = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP' })
const fecha = new Intl.DateTimeFormat('es-CL', { dateStyle: 'medium', timeZone: 'UTC' })
const fechaHora = new Intl.DateTimeFormat('es-CL', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Santiago',
})

export function formatoCLP(monto: number) {
  return moneda.format(monto)
}

export function formatoFecha(valor: string) {
  return fecha.format(new Date(valor))
}

export function formatoFechaHora(valor: string) {
  // SQLite puede devolver una fecha UTC sin el sufijo de zona.
  const conZona = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(valor)
  return fechaHora.format(new Date(conZona ? valor : valor + 'Z'))
}

export const estadosDeuda: Record<EstadoDeuda, string> = {
  al_dia: 'Al día',
  morosa: 'Morosa',
  en_juicio: 'En juicio',
  concursal: 'Concursal',
  pagada: 'Pagada',
}

export const estadosPromesa: Record<EstadoPromesa, string> = {
  vigente: 'Vigente',
  cumplida: 'Cumplida',
  incumplida: 'Incumplida',
  reemplazada: 'Reemplazada',
}

export const canales: Record<Canal, string> = {
  llamada: 'Llamada', visita: 'Visita', sms: 'SMS', email: 'Correo', whatsapp: 'WhatsApp',
}

export const roles: Record<Rol, string> = {
  deudor: 'Deudor', agente: 'Agente', sistema: 'Sistema',
}

export const accionesTurno: Record<TipoAccion, string> = {
  link_pago: 'Generó un link de pago',
  promesa: 'Registró una promesa de pago',
  derivacion: 'Derivó a un ejecutivo',
  bloqueo_guardrail: 'Su respuesta fue bloqueada por el guardrail',
  consulta: 'Consultó la deuda',
}
