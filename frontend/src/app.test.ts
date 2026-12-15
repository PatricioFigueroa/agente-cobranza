// @vitest-environment jsdom
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import App from './App.vue'
import { api, ErrorApi, guardarToken, type DeudorDetalle, type DeudorResumen, type ResultadoTurno } from './api'
import InformeCartera from './components/InformeCartera.vue'
import { formatoCLP } from './formato'
import { rutas } from './router'

const resumen: DeudorResumen = {
  id: 1, nombre: 'Camila Soto', rut: '12.345.***-*', saldo_total: 245000,
  dias_mora_max: 36, estado: 'morosa',
}
const detalle: DeudorDetalle = {
  ...resumen, telefono: '+56 9 **** 1234', derivada: false, gestiones: [], promesas: [], links: [],
  deudas: [{
    id: 7, acreedor: 'Comercial Demo', producto: 'Crédito de consumo',
    monto_original: 300000, saldo: 245000, cuota_minima: 15000,
    vencimiento: '2026-11-01', dias_mora: 36, estado: 'morosa',
  }],
}

async function abrir(
  ruta: string,
  responder: (url: string, init?: RequestInit) => Response | Promise<Response>,
  autenticacion = false,
) {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url === '/api/health') return Promise.resolve(Response.json({ ok: true, llm: 'guionado' }))
    if (url === '/api/sesion' && !autenticacion) {
      return Promise.resolve(Response.json({ rol: 'operador', autenticacion_requerida: false }))
    }
    return Promise.resolve(responder(url, init))
  }))
  const router = createRouter({ history: createMemoryHistory(), routes: rutas })
  await router.push(ruta)
  const pantalla = mount(App, { global: { plugins: [router] } })
  await flushPromises()
  return { pantalla, router }
}

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.unstubAllGlobals()
  guardarToken('')
})

it('formatea pesos chilenos sin decimales', () => {
  expect(formatoCLP(1234567)).toBe('$1.234.567')
  expect(formatoCLP(0)).toBe('$0')
})

it('muestra los deudores de la cartera y aplica el filtro en la URL', async () => {
  const { pantalla, router } = await abrir('/', (url) => {
    if (url === '/api/deudores') return Response.json([resumen, {
      ...resumen, id: 2, nombre: 'Diego Díaz', rut: '23.456.***-*', estado: 'pagada',
      saldo_total: 0, dias_mora_max: 0,
    }])
    if (url === '/api/deudores?estado=morosa') return Response.json([resumen])
    if (url === '/api/cartera/resumen') return Response.json({
      total_deudores: 2, saldo_total: 245000, derivadas: 0, promesas_vigentes: 0, gestiones: 0,
      deudores_por_estado: { al_dia: 0, morosa: 1, en_juicio: 0, concursal: 0, pagada: 1 },
      informes_disponibles: false,
    })
    if (url === '/api/deudores/1') return Response.json(detalle)
    if (url === '/api/deudores/1/conversacion') return Response.json([])
    throw new Error(`Solicitud inesperada ${url}`)
  })

  expect(pantalla.text()).toContain('Agente guionado, sin LLM')
  expect(pantalla.get('dl[aria-label="Indicadores de cartera"]').text()).toContain('$245.000')
  const fila = pantalla.get('tbody tr')
  expect(fila.text()).toContain('Camila Soto')
  expect(fila.text()).toContain('12.345.***-*')
  expect(fila.text()).toContain('$245.000')
  expect(fila.text()).toContain('36')
  expect(fila.text()).toContain('Morosa')
  expect(fila.get('a').attributes('href')).toBe('/deudores/1')
  expect(pantalla.findAll('tbody tr')).toHaveLength(2)

  await pantalla.get('#buscar-titular').setValue('DIAZ')
  expect(pantalla.findAll('tbody tr')).toHaveLength(1)
  expect(pantalla.get('tbody tr').text()).toContain('Diego Díaz')
  await pantalla.get('#buscar-titular').setValue('')

  const morosa = pantalla.get('[role="group"] button[data-estado="morosa"]')
  await morosa.trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.query.estado).toBe('morosa')
  expect(morosa.attributes('aria-pressed')).toBe('true')
  expect(pantalla.findAll('tbody tr')).toHaveLength(1)

  await pantalla.get('tbody tr').trigger('click')
  await flushPromises()
  expect(router.currentRoute.value.path).toBe('/deudores/1')
  expect(pantalla.get('h1').text()).toBe('Camila Soto')
})

it('pide una credencial y restringe las gestiones y el chat con el rol de lectura', async () => {
  const { pantalla } = await abrir('/deudores/1', (url, init) => {
    const token = new Headers(init?.headers).get('Authorization')
    if (token !== 'Bearer credencial-prueba') return new Response(null, { status: 401 })
    if (url === '/api/sesion') return Response.json({ rol: 'lectura', autenticacion_requerida: true })
    if (url === '/api/deudores/1') return Response.json(detalle)
    if (url === '/api/deudores/1/conversacion') return Response.json([])
    throw new Error(`Solicitud inesperada ${url}`)
  }, true)

  expect(pantalla.get('h1').text()).toBe('Acceso a cartera')
  await pantalla.get('#credencial').setValue('otra-credencial')
  await pantalla.get('form').trigger('submit')
  await flushPromises()
  expect(pantalla.get('[role="alert"]').text()).toBe('La credencial no es válida.')

  await pantalla.get('#credencial').setValue('credencial-prueba')
  await pantalla.get('form').trigger('submit')
  await flushPromises()
  expect(pantalla.get('h1').text()).toBe('Camila Soto')
  expect(pantalla.get('.rol').text()).toBe('Solo lectura')
  expect(pantalla.find('button[aria-label="Registrar gestión por llamada"]').exists()).toBe(false)
  expect(pantalla.find('textarea').exists()).toBe(false)

  await pantalla.get('.salir').trigger('click')
  expect(pantalla.get('h1').text()).toBe('Acceso a cartera')
})

it('permite solicitar un informe nuevo cuando el anterior vence', async () => {
  vi.useFakeTimers()
  const crear = vi.spyOn(api, 'crearInforme').mockResolvedValue({ id: 'ejemplo', estado: 'pendiente', resumen: null })
  const consultar = vi.spyOn(api, 'informe').mockRejectedValue(new ErrorApi(404))
  try {
    const pantalla = mount(InformeCartera, { props: { puedeEditar: true } })
    const generar = pantalla.get('button')
    await generar.trigger('click')
    await flushPromises()
    expect(generar.element.disabled).toBe(true)

    await vi.advanceTimersByTimeAsync(1000)
    expect(pantalla.get('[role="alert"]').text()).toContain('El informe venció')
    expect(generar.element.disabled).toBe(false)
    await generar.trigger('click')
    expect(crear).toHaveBeenCalledTimes(2)
  } finally {
    crear.mockRestore()
    consultar.mockRestore()
    vi.useRealTimers()
  }
})

it('muestra en una alerta el motivo de una gestión bloqueada con HTTP 409', async () => {
  const motivo = 'Ya se registró una llamada o visita en los últimos 7 días.'
  const { pantalla } = await abrir('/deudores/1', (url, init) => {
    if (url === '/api/deudores/1') return Response.json(detalle)
    if (url === '/api/deudores/1/conversacion') return Response.json([])
    if (url === '/api/deudores/1/gestiones' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual({ canal: 'llamada' })
      return Response.json({ detail: { codigo: 'limite_llamadas_visitas', motivo } }, { status: 409 })
    }
    throw new Error(`Solicitud inesperada ${url}`)
  })

  await pantalla.get('button[aria-label="Registrar gestión por llamada"]').trigger('click')
  await flushPromises()
  expect(pantalla.get('[role="alert"]').text()).toContain('Gestión bloqueada')
  expect(pantalla.get('[role="alert"]').text()).toContain(motivo)
})

it('agrega el turno al chat, actualiza el detalle y deshabilita el envío al derivar', async () => {
  const creadoEn = '2026-12-03T13:00:00Z'
  let responderTurno: (respuesta: Response) => void = () => { throw new Error('El turno no se envió') }
  let turnoRespondido = false
  const { pantalla } = await abrir('/deudores/1', (url, init) => {
    if (url === '/api/deudores/1') return Response.json({
      ...detalle,
      derivada: turnoRespondido,
      links: turnoRespondido ? [{
        id: 5, deuda_id: 7, monto: 15000, url: 'https://pagos.demo/abc', creado_en: creadoEn,
      }] : [],
    })
    if (url === '/api/deudores/1/conversacion' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual({ texto: 'Quiero un link y hablar con un ejecutivo' })
      return new Promise(resolve => { responderTurno = resolve })
    }
    if (url === '/api/deudores/1/conversacion') return Response.json([
      { id: 9, rol: 'agente', texto: 'Hola, ¿en qué te puedo ayudar?', creado_en: creadoEn },
    ])
    throw new Error(`Solicitud inesperada ${url}`)
  })

  expect(pantalla.get('[role="log"]').text()).toContain('Hola, ¿en qué te puedo ayudar?')
  expect(pantalla.get('label[for="mensaje"]').text()).toContain('Mensaje')
  await pantalla.get('textarea').setValue('Quiero un link y hablar con un ejecutivo')
  await pantalla.get('form').trigger('submit')
  expect(pantalla.text()).toContain('escribiendo…')

  turnoRespondido = true
  const resultado: ResultadoTurno = {
    respuesta: { id: 11, rol: 'agente', texto: 'Un ejecutivo continuará esta conversación.', creado_en: creadoEn },
    acciones: [
      { tipo: 'link_pago', detalle: 'Link de pago generado' },
      { tipo: 'derivacion', detalle: 'El deudor pidió hablar con un ejecutivo' },
    ],
    derivado: true,
  }
  responderTurno(Response.json(resultado))
  await flushPromises()

  const chat = pantalla.get('[role="log"]')
  expect(chat.get('[data-rol="deudor"]').text()).toContain('Quiero un link y hablar con un ejecutivo')
  expect(chat.findAll('[data-rol="agente"]').at(-1)?.text()).toContain(resultado.respuesta.texto)
  expect(chat.text()).toContain('Generó un link de pago')
  expect(chat.text()).toContain('Derivó a un ejecutivo')
  expect(pantalla.find('a[href="https://pagos.demo/abc"]').exists()).toBe(true)
  expect(pantalla.get('textarea').element.disabled).toBe(true)
  expect(pantalla.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  expect(pantalla.text()).toContain('Conversación derivada a un ejecutivo')
  expect(pantalla.text()).not.toContain('escribiendo…')
})

it('muestra las acciones guardadas, incluido un bloqueo, al recargar la conversación', async () => {
  const { pantalla } = await abrir('/deudores/1', (url) => {
    if (url === '/api/deudores/1') return Response.json(detalle)
    if (url === '/api/deudores/1/conversacion') return Response.json([
      { id: 3, rol: 'deudor', texto: 'Quiero pagar', acciones: [], creado_en: '2026-12-03T13:00:00Z' },
      {
        id: 4, rol: 'agente', texto: 'No pude confirmar la información.', creado_en: '2026-12-03T13:00:01Z',
        acciones: [{ tipo: 'bloqueo_guardrail', detalle: 'La respuesta contenía un monto no verificado.' }],
      },
    ])
    throw new Error(`Solicitud inesperada ${url}`)
  })

  const accion = pantalla.get('[role="log"] [data-accion="bloqueo_guardrail"]')
  expect(accion.text()).toContain('Su respuesta fue bloqueada por el guardrail')
  expect(accion.attributes('title')).toBe('La respuesta contenía un monto no verificado.')
})

it('reabre la ficha con el chat deshabilitado cuando el detalle indica derivación', async () => {
  const { pantalla } = await abrir('/deudores/1', (url) => {
    if (url === '/api/deudores/1') return Response.json({ ...detalle, derivada: true })
    if (url === '/api/deudores/1/conversacion') return Response.json([
      { id: 11, rol: 'agente', texto: 'Un ejecutivo continuará esta conversación.', creado_en: '2026-12-03T13:00:00Z' },
    ])
    throw new Error(`Solicitud inesperada ${url}`)
  })

  expect(pantalla.get('[role="log"] [data-rol="agente"]').text()).toContain('Un ejecutivo continuará esta conversación.')
  expect(pantalla.get('textarea').element.disabled).toBe(true)
  expect(pantalla.text()).toContain('Conversación derivada a un ejecutivo')
})
