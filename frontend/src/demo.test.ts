import { expect, it, vi } from 'vitest'
import { crearApiDemo } from './demo'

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
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-02-28T01:00:00Z'))
  try {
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
  } finally {
    vi.useRealTimers()
  }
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
  vi.useFakeTimers()
  try {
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
  } finally {
    vi.useRealTimers()
  }
})
