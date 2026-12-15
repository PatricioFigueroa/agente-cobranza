import type {
  Accion, Canal, DeudorDetalle, DeudorResumen, EstadoDeuda, Gestion, IndicadoresCartera,
  Informe, Mensaje, ResultadoTurno, RolAcceso, Salud, Sesion,
} from './api'
import { ErrorApi } from './error-api'
import { formatoCLP, formatoFecha } from './formato'

const dia = 86_400_000
const fechaChile = new Intl.DateTimeFormat('es-CL', {
  timeZone: 'America/Santiago', year: 'numeric', month: '2-digit', day: '2-digit',
})
const intencionPromesa = /^(?:prometo pagar|me comprometo a pagar|pagare)\b/
const datosPromesa = /^\s+\$?\s*(\d{1,3}(?:\.\d{3})+|\d+)(?:\s+pesos)?\s+(?:manana|(?:en|dentro de)\s+(\d+)\s+dias?|(?:el|para(?: el)?)\s+(\d{4}-\d{2}-\d{2}))[.!]?$/
const solicitaLink = /^(?:quiero|necesito|dame|enviame|genera|me (?:das|envias|mandas))\s+(?:(?:un|el)\s+)?(?:link|enlace)(?: de pago| para pagar(?: la cuota(?: minima)?| el saldo)?)?[.!?]?$/
const solicitaPago = /^quiero pagar(?: la cuota(?: minima)?| el saldo)?[.!]?$/

function fechaRelativa(dias: number) {
  return new Date(Date.now() + dias * dia).toISOString()
}

function interpretarPromesa(entrada: string) {
  const datos = entrada.replace(intencionPromesa, '').match(datosPromesa)
  if (!datos) return null

  const monto = Number(datos[1]?.replace(/\./g, ''))
  const { year, month, day } = Object.fromEntries(fechaChile.formatToParts(new Date()).map(({ type, value }) => [type, value]))
  const hoy = Date.parse(`${year}-${month}-${day}`)
  const fechaIndicada = datos[3]
  const dias = Number(datos[2] ?? 1)
  const fecha = fechaIndicada ? Date.parse(fechaIndicada) : hoy + dias * dia
  if (!Number.isSafeInteger(monto) || !(fecha >= hoy + dia && fecha <= hoy + 30 * dia)) return null

  const fechaCompromiso = new Date(fecha).toISOString().slice(0, 10)
  if (fechaIndicada && fechaIndicada !== fechaCompromiso) return null
  return { monto, fechaCompromiso }
}

function crearCasos(): DeudorDetalle[] {
  const perfiles: [string, EstadoDeuda, number, number, string, string][] = [
    ['Alma Prado Vega', 'al_dia', 155_000, -12, 'Banco Andino', 'Tarjeta de crédito'],
    ['Bruno Mella Ríos', 'morosa', 89_500, 5, 'Tienda Pacífico', 'Crédito en cuotas'],
    ['Clara Nieves Soto', 'morosa', 240_000, 19, 'Caja Los Aromos', 'Crédito social'],
    ['Darío Lagos Vera', 'morosa', 434_900, 42, 'Banco Andino', 'Crédito de consumo'],
    ['Elisa Fuentes Mora', 'morosa', 690_000, 94, 'Financiera Cumbre', 'Crédito automotriz'],
    ['Felipe Rivas Luna', 'en_juicio', 925_000, 148, 'Banco Andino', 'Línea de crédito'],
    ['Gala Leiva Pino', 'concursal', 1_250_000, 183, 'Financiera Cumbre', 'Crédito de consumo'],
    ['Hugo Vidal Paz', 'pagada', 0, 0, 'Caja Los Aromos', 'Crédito social'],
  ]
  return perfiles.map(([nombre, estado, saldo, mora, acreedor, producto], index) => {
    const id = index + 1
    const minima = Math.ceil(saldo / 5 / 1000) * 1000
    return {
      id, nombre, estado, saldo_total: saldo, dias_mora_max: Math.max(mora, 0),
      rut: `DEMO-${String(id).padStart(3, '0')}`,
      telefono: `+56 9 **** 00${String(id).padStart(2, '0')}`,
      derivada: id === 5,
      deudas: [{
        id, acreedor, producto, saldo, monto_original: saldo + 65_000, cuota_minima: minima,
        vencimiento: fechaRelativa(-mora).slice(0, 10), dias_mora: Math.max(mora, 0), estado,
      }],
      gestiones: id === 2 ? [{
        id, canal: 'llamada', creada_en: fechaRelativa(-1), resultado: 'Contacto simulado',
      }] : [],
      promesas: id === 3 ? [{
        id, deuda_id: id, monto: minima, fecha_compromiso: fechaRelativa(5).slice(0, 10), estado: 'vigente',
      }] : [],
      links: [],
    }
  })
}

function esLlamada(canal: Canal) {
  return canal === 'llamada' || canal === 'visita'
}

export function crearApiDemo() {
  let rol: RolAcceso = 'operador'
  let siguienteId = 50
  const casos = crearCasos()
  const mensajes = new Map<number, Mensaje[]>()
  const informes = new Map<string, { listoEn: number; resumen: IndicadoresCartera }>()

  function caso(id: number) {
    const encontrado = casos.find(item => item.id === id)
    if (!encontrado) throw new ErrorApi(404)
    return encontrado
  }

  function comprobarPermiso() {
    if (rol !== 'operador') throw new ErrorApi(403)
  }

  function indicadores(): IndicadoresCartera {
    const resumen: IndicadoresCartera = {
      total_deudores: casos.length,
      saldo_total: 0,
      deudores_por_estado: { al_dia: 0, morosa: 0, en_juicio: 0, concursal: 0, pagada: 0 },
      derivadas: 0,
      promesas_vigentes: 0,
      gestiones: 0,
    }
    for (const item of casos) {
      resumen.saldo_total += item.saldo_total
      resumen.deudores_por_estado[item.estado] += 1
      resumen.derivadas += Number(item.derivada)
      resumen.promesas_vigentes += item.promesas.filter(promesa => promesa.estado === 'vigente').length
      resumen.gestiones += item.gestiones.length
    }
    return resumen
  }

  return {
    elegirRol(valor: RolAcceso) { rol = valor },
    async salud(): Promise<Salud> { return { ok: true, llm: 'guionado' } },
    async sesion(): Promise<Sesion> { return { rol, autenticacion_requerida: false } },
    async resumen() { return { ...indicadores(), informes_disponibles: true } },
    async crearInforme(): Promise<Informe> {
      comprobarPermiso()
      const id = `demo-${siguienteId++}`
      informes.set(id, { listoEn: Date.now() + 900, resumen: indicadores() })
      return { id, estado: 'pendiente', resumen: null }
    },
    async informe(id: string): Promise<Informe> {
      const item = informes.get(id)
      if (!item) throw new ErrorApi(404)
      if (Date.now() < item.listoEn) return { id, estado: 'pendiente', resumen: null }
      return { id, estado: 'completado', resumen: structuredClone(item.resumen) }
    },
    async listarDeudores(estado?: EstadoDeuda): Promise<DeudorResumen[]> {
      return casos.filter(item => !estado || item.estado === estado)
        .map(({ id, nombre, rut, saldo_total, dias_mora_max, estado }) => ({ id, nombre, rut, saldo_total, dias_mora_max, estado }))
    },
    async detalle(id: number) { return structuredClone(caso(id)) },
    async registrarGestion(id: number, canal: Canal): Promise<Gestion> {
      comprobarPermiso()
      const item = caso(id)
      if (item.estado === 'en_juicio' || item.estado === 'concursal') {
        throw new ErrorApi(409, { codigo: 'deuda_judicial', motivo: 'La deuda simulada está en juicio o en un procedimiento concursal.' })
      }
      const recientes = item.gestiones.filter(gestion =>
        esLlamada(gestion.canal) === esLlamada(canal) && Date.now() - Date.parse(gestion.creada_en) < 7 * dia,
      )
      if (esLlamada(canal) && recientes.length) {
        throw new ErrorApi(409, { codigo: 'limite_llamadas_visitas', motivo: 'Ya se registró una llamada o visita en los últimos 7 días.' })
      }
      if (!esLlamada(canal) && recientes.length >= 2) {
        throw new ErrorApi(409, { codigo: 'limite_mensajes', motivo: 'Se alcanzó el límite de mensajes de cobranza simulados.' })
      }
      if (!esLlamada(canal) && recientes.some(gestion => Date.now() - Date.parse(gestion.creada_en) < 2 * dia)) {
        throw new ErrorApi(409, { codigo: 'separacion_minima', motivo: 'Aún no se cumple el plazo mínimo entre mensajes simulados.' })
      }
      const gestion = { id: siguienteId++, canal, creada_en: fechaRelativa(0), resultado: 'Contacto simulado' }
      item.gestiones.push(gestion)
      return { ...gestion }
    },
    async conversacion(id: number): Promise<Mensaje[]> {
      caso(id)
      return structuredClone(mensajes.get(id) ?? [])
    },
    async enviarMensaje(id: number, texto: string): Promise<ResultadoTurno> {
      comprobarPermiso()
      const item = caso(id)
      if (item.derivada) throw new ErrorApi(409)
      const historial = mensajes.get(id) ?? []
      const creada = fechaRelativa(0)
      historial.push({ id: siguienteId++, rol: 'deudor', texto, creado_en: creada })
      const acciones: Accion[] = []
      const entrada = texto.trim().toLocaleLowerCase('es-CL').normalize('NFD')
        .replace(/\p{Diacritic}/gu, '').replace(/\s+/g, ' ')
      const deuda = item.deudas[0]
      const minimo = deuda ? Math.min(deuda.cuota_minima, deuda.saldo) : 0
      let respuesta = 'Puedo consultar el saldo, simular un enlace de pago o registrar una promesa.'
      if (/ejecutiv|persona|derivar/.test(entrada) || item.estado === 'en_juicio' || item.estado === 'concursal') {
        item.derivada = true
        acciones.push({ tipo: 'derivacion', detalle: 'La conversación simulada pasó a revisión humana.' })
        respuesta = 'Un ejecutivo continuará esta conversación simulada.'
      } else if (deuda && intencionPromesa.test(entrada)) {
        const promesa = interpretarPromesa(entrada)
        if (promesa && promesa.monto > 0 && promesa.monto >= minimo && promesa.monto <= deuda.saldo) {
          for (const promesa of item.promesas) {
            if (promesa.estado === 'vigente') promesa.estado = 'reemplazada'
          }
          item.promesas.push({ id: siguienteId++, deuda_id: deuda.id, monto: promesa.monto, fecha_compromiso: promesa.fechaCompromiso, estado: 'vigente' })
          acciones.push({ tipo: 'promesa', detalle: 'Se registró la promesa en esta demo.' })
          respuesta = `Registré la promesa simulada de ${formatoCLP(promesa.monto)} para el ${formatoFecha(promesa.fechaCompromiso)}.`
        } else {
          respuesta = deuda.saldo > 0
            ? `Indique un monto entre ${formatoCLP(minimo)} y ${formatoCLP(deuda.saldo)} y una fecha entre mañana y los próximos 30 días.`
            : 'Esta ficha no tiene saldo pendiente para registrar una promesa.'
        }
      } else if (deuda && (solicitaPago.test(entrada) || solicitaLink.test(entrada.replace(/^¿/, '')))) {
        const monto = / el saldo[.!?]?$/.test(entrada) ? deuda.saldo : minimo
        if (monto > 0) {
          item.links.push({ id: siguienteId++, deuda_id: deuda.id, monto, url: '', creado_en: creada })
          acciones.push({ tipo: 'link_pago', detalle: 'Se generó un enlace de pago simulado.' })
          respuesta = `El enlace simulado de ${formatoCLP(monto)} está en la ficha.`
        } else {
          respuesta = 'Esta ficha no tiene saldo pendiente para generar un enlace de pago.'
        }
      } else if (deuda && /\bcuota\b/.test(entrada)) {
        acciones.push({ tipo: 'consulta', detalle: 'Se consultó la cuota mínima de la ficha ficticia.' })
        respuesta = `La cuota mínima simulada es de ${formatoCLP(minimo)}.`
      } else if (/\b(?:cuanto debo|debo|saldo|deuda)\b/.test(entrada)) {
        acciones.push({ tipo: 'consulta', detalle: 'Se consultó el saldo de la ficha ficticia.' })
        respuesta = `El saldo simulado es de ${formatoCLP(item.saldo_total)}.`
      }
      const mensaje: Mensaje = { id: siguienteId++, rol: 'agente', texto: respuesta, acciones, creado_en: creada }
      historial.push(mensaje)
      mensajes.set(id, historial)
      return { respuesta: mensaje, acciones, derivado: item.derivada }
    },
  }
}
