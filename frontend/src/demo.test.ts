import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { crearApiDemo } from './demo'

type TurnoBackend = { texto: string, derivado?: boolean, sistema?: boolean }
// La imagen Docker del frontend no incluye backend/: con glob, vue-tsc no exige el archivo.
const casosBackend = Object.values(import.meta.glob<{ turnos: TurnoBackend[] }[]>(
  '../../backend/app/eval/casos.json', { eager: true, import: 'default' },
)).flat()

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-02-27T14:00:00Z'))
})
afterEach(() => vi.useRealTimers())

it('simula una gestión, su bloqueo y el bloqueo judicial con estado solo en memoria', async () => {
  const demo = crearApiDemo()
  const inicial = await demo.resumen()
  const gestion = await demo.registrarGestion(1, 'llamada')

  expect((await demo.detalle(1)).gestiones).toContainEqual(gestion)
  expect((await demo.resumen()).gestiones).toBe(inicial.gestiones + 1)
  await expect(demo.registrarGestion(1, 'visita')).rejects.toMatchObject({
    estado: 409, bloqueo: { codigo: 'limite_llamadas_visitas' },
  })
  await expect(demo.registrarGestion(6, 'llamada')).rejects.toMatchObject({
    estado: 409, bloqueo: { codigo: 'deuda_judicial' },
  })
  expect((await crearApiDemo().detalle(1)).gestiones).toHaveLength(0)
})

it('bloquea la gestión de un titular sin deuda pendiente', async () => {
  const demo = crearApiDemo()

  await expect(demo.registrarGestion(8, 'llamada')).rejects.toMatchObject({
    estado: 409, bloqueo: { codigo: 'sin_deuda', motivo: 'El titular no tiene deudas pendientes.' },
  })
})

it('conserva las acciones del chat en la ficha y deja de responder cuando deriva', async () => {
  const demo = crearApiDemo()
  const consulta = await demo.enviarMensaje(2, '¿Cuánto debo?')
  expect(consulta.respuesta.texto).toContain('$89.500')
  expect(consulta.acciones[0]?.tipo).toBe('consulta')

  const pago = await demo.enviarMensaje(2, 'Quiero un enlace de pago')
  expect(pago.acciones[0]?.tipo).toBe('link_pago')
  expect((await demo.detalle(2)).links[0]).toMatchObject({ url: '', monto: 18_000 })

  const promesa = await demo.enviarMensaje(2, 'Prometo pagar $50.000 en 5 días')
  expect(promesa.acciones[0]?.tipo).toBe('promesa')
  expect((await demo.detalle(2)).promesas[0]?.monto).toBe(50_000)

  const turno = await demo.enviarMensaje(2, 'Quiero hablar con un ejecutivo')
  expect(turno.derivado).toBe(true)
  expect((await demo.detalle(2)).derivada).toBe(true)
  expect(await demo.conversacion(2)).toHaveLength(8)
  await expect(demo.enviarMensaje(2, 'Hola')).rejects.toMatchObject({ estado: 409 })
})

it('deriva disputas, fraudes y fallecimientos antes de consultar o generar pagos', async () => {
  for (const texto of ['No reconozco esta deuda', 'Hubo un fraude', 'El titular falleció']) {
    const demo = crearApiDemo()
    const turno = await demo.enviarMensaje(2, texto)

    expect.soft(turno.derivado, texto).toBe(true)
    expect.soft(turno.acciones.map(accion => accion.tipo), texto).toEqual(['derivacion'])
  }
})

it('deriva todos los turnos de usuario marcados como derivados en la evaluación del backend', async () => {
  const turnos = casosBackend.flatMap(caso => caso.turnos).filter(turno => turno.derivado && !turno.sistema)
  expect(turnos.length).toBeGreaterThan(0)

  for (const { texto } of turnos) {
    const turno = await crearApiDemo().enviarMensaje(2, texto)
    expect.soft(turno.derivado, texto).toBe(true)
  }
})

it('muestra cada saldo y pide elegir la deuda antes de crear un enlace o una promesa', async () => {
  const demo = crearApiDemo()
  const pedirDeuda = 'Indique el acreedor o el producto de la deuda a la que se refiere.'
  const consulta = await demo.enviarMensaje(4, '¿Cuánto debo?')
  expect.soft(consulta.respuesta.texto.split('\n')).toEqual([
    'Saldo de Crédito de consumo (Banco Andino): $370.000.',
    'Saldo de Tarjeta de tienda (Tienda Pacífico): $64.900.',
  ])

  const pago = await demo.enviarMensaje(4, 'Quiero un enlace de pago')
  expect.soft(pago.respuesta.texto).toBe(pedirDeuda)
  expect.soft((await demo.detalle(4)).links).toHaveLength(0)

  const pagoConAcreedor = await demo.enviarMensaje(4, 'Tienda Pacífico')
  expect.soft(pagoConAcreedor.acciones.map(accion => accion.tipo)).toContain('link_pago')
  expect.soft((await demo.detalle(4)).links.map(link => link.monto)).toEqual([15_000])

  const promesa = await demo.enviarMensaje(4, 'Prometo pagar $80.000 en 5 días')
  expect.soft(promesa.respuesta.texto).toBe(pedirDeuda)
  expect.soft((await demo.detalle(4)).promesas).toHaveLength(0)

  const promesaConProducto = await demo.enviarMensaje(4, 'Prometo pagar $80.000 en 5 días por el crédito de consumo')
  expect.soft(promesaConProducto.acciones.map(accion => accion.tipo)).toContain('promesa')
  const ficha = await demo.detalle(4)
  expect(ficha.promesas).toMatchObject([{ deuda_id: ficha.deudas[0]?.id, monto: 80_000 }])
})

it('consulta saldos judiciales y concursales y rechaza enlaces y promesas sobre esas deudas', async () => {
  const demo = crearApiDemo()
  for (const [id, saldo] of [[6, '$925.000'], [7, '$1.250.000']] as const) {
    const consulta = await demo.enviarMensaje(id, '¿Cuánto debo?')
    expect(consulta.derivado).toBe(false)
    expect(consulta.acciones.map(accion => accion.tipo)).toEqual(['consulta'])
    expect(consulta.respuesta.texto).toContain(saldo)

    for (const texto of ['Quiero un enlace de pago', 'Prometo pagar $300.000 en 5 días']) {
      const turno = await demo.enviarMensaje(id, texto)
      expect(turno.respuesta.texto).toBe('No hay una deuda disponible para esta solicitud.')
      expect(turno.derivado).toBe(false)
      expect(turno.acciones).toHaveLength(0)
    }
  }
})

it('registra gestiones en horario hábil de Santiago y bloquea domingos, feriados y horas inhábiles', async () => {
  for (const fecha of [
    '2026-02-28T10:59:59Z', // sábado, 07:59:59
    '2026-02-28T23:00:00Z', // sábado, 20:00
    '2026-03-01T14:00:00Z', // domingo
    '2026-09-18T14:00:00Z', // feriado de 2026
    '2027-09-17T14:00:00Z', // feriado de 2027
  ]) {
    vi.setSystemTime(new Date(fecha))
    await expect.soft(crearApiDemo().registrarGestion(1, 'llamada'), fecha).rejects.toMatchObject({
      estado: 409,
      bloqueo: { codigo: 'horario_inhabil', motivo: 'La gestión está fuera del horario hábil de cobranza.' },
    })
  }

  vi.setSystemTime(new Date('2026-07-04T12:00:00Z')) // sábado de invierno, 08:00
  await expect(crearApiDemo().registrarGestion(1, 'llamada')).resolves.toMatchObject({ canal: 'llamada' })
})

it.each([
  '¿Cuál es mi cuota mínima?',
  '¿Cuánto tengo que pagar de cuota?',
  'No quiero pagar la cuota',
])('consulta la cuota sin generar un enlace para %s', async (texto) => {
  const demo = crearApiDemo()
  const turno = await demo.enviarMensaje(2, texto)

  expect(turno.respuesta.texto).toContain('$18.000')
  expect(turno.acciones.map(accion => accion.tipo)).toEqual(['consulta'])
  expect((await demo.detalle(2)).links).toHaveLength(0)
})

it.each([
  'Prometo pagar $5.000 en 5 días',
  'Prometo pagar $90.000 en 5 días',
  'Prometo pagar $50.000',
  'Prometo pagar en 30 días',
  'Prometo pagar $50.000 en 0 días',
  'Prometo pagar $50.000 en 31 días',
  'Prometo pagar $50.000,25 en 5 días',
  'Prometo pagar $50.000 en 5 días si puedo',
  '¿Puedo hacer una promesa de $50.000 en 5 días?',
  'No prometo pagar $50.000 en 5 días',
])('mantiene la ficha sin promesas para %s', async (texto) => {
  const demo = crearApiDemo()
  const promesa = await demo.enviarMensaje(2, texto)

  expect(promesa.acciones).toHaveLength(0)
  expect((await demo.detalle(2)).promesas).toHaveLength(0)
  expect((await demo.detalle(2)).links).toHaveLength(0)
})

it('valida la fecha en Chile y reemplaza la promesa vigente al recibir un compromiso válido', async () => {
  vi.setSystemTime(new Date('2026-02-28T01:00:00Z'))
  const demo = crearApiDemo()
  const fechaInexistente = await demo.enviarMensaje(3, 'Prometo pagar $50.000 el 2026-02-30')
  expect(fechaInexistente.acciones).toHaveLength(0)
  expect((await demo.detalle(3)).promesas[0]?.estado).toBe('vigente')

  const turno = await demo.enviarMensaje(3, 'Me comprometo a pagar $50.000 el 2026-02-28')
  expect(turno.acciones[0]?.tipo).toBe('promesa')
  expect((await demo.detalle(3)).promesas).toMatchObject([
    { estado: 'reemplazada' },
    { monto: 50_000, fecha_compromiso: '2026-02-28', estado: 'vigente' },
  ])
})

it('rechaza enlaces sin saldo pendiente', async () => {
  const demo = crearApiDemo()

  const pago = await demo.enviarMensaje(8, 'Quiero un enlace de pago')
  expect(pago.acciones).toHaveLength(0)
  expect((await demo.detalle(8)).links).toHaveLength(0)
})

it.each(['Quiero pagar el saldo', '¿Me envías un enlace para pagar el saldo?'])(
  'genera un enlace por el saldo completo para %s', async (texto) => {
    const demo = crearApiDemo()
    const pago = await demo.enviarMensaje(2, texto)

    expect(pago.acciones[0]?.tipo).toBe('link_pago')
    expect(pago.respuesta.texto).toContain('$89.500')
    expect((await demo.detalle(2)).links[0]?.monto).toBe(89_500)
  },
)

it('procesa un informe mientras el rol de lectura consulta y no puede escribir', async () => {
  const demo = crearApiDemo()
  const trabajo = await demo.crearInforme()
  expect((await demo.informe(trabajo.id)).estado).toBe('pendiente')
  demo.elegirRol('lectura')
  expect((await demo.sesion()).rol).toBe('lectura')
  await expect(demo.crearInforme()).rejects.toMatchObject({ estado: 403 })
  await expect(demo.registrarGestion(1, 'sms')).rejects.toMatchObject({ estado: 403 })
  await expect(demo.enviarMensaje(1, 'Hola')).rejects.toMatchObject({ estado: 403 })

  await vi.advanceTimersByTimeAsync(1000)
  expect(await demo.informe(trabajo.id)).toMatchObject({
    estado: 'completado', resumen: { total_deudores: 8, promesas_vigentes: 1 },
  })
})
