<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { api, esDemo, type Accion, type Mensaje } from '../api'
import { accionesTurno, formatoCLP, formatoFechaHora, roles } from '../formato'

type Burbuja = Pick<Mensaje, 'rol' | 'texto'> & {
  clave: string
  creado_en?: string
  acciones?: Accion[]
}

const { id, nombre, derivada, puedeEditar, montoEjemplo } = defineProps<{
  id: number; nombre: string; derivada: boolean; puedeEditar: boolean; montoEjemplo: number
}>()
const emit = defineEmits<{ turno: [] }>()
const avisoSistema = 'Un ejecutivo continuará esta conversación.'
const mensajes = ref<Burbuja[]>([])
const historial = ref<HTMLElement>()
const campoMensaje = ref<HTMLTextAreaElement>()
const texto = ref('')
const cargando = ref(true)
const errorHistorial = ref(false)
const errorEnvio = ref(false)
const enviando = ref(false)
const listo = computed(() => !cargando.value && !errorHistorial.value && !derivada && puedeEditar)
const ejemplos = computed(() => [
  { etiqueta: 'Consultar saldo', mensaje: '¿Cuánto debo?' },
  ...(montoEjemplo > 0 ? [
    { etiqueta: 'Simular pago', mensaje: 'Quiero un enlace para pagar la cuota' },
    { etiqueta: 'Prometer un pago', mensaje: `Prometo pagar ${formatoCLP(montoEjemplo)} en 5 días` },
  ] : []),
  { etiqueta: 'Pedir un ejecutivo', mensaje: 'Quiero hablar con un ejecutivo' },
])

function usarEjemplo(mensaje: string) {
  texto.value = mensaje
  campoMensaje.value?.focus()
}

function burbuja(mensaje: Mensaje, acciones?: Accion[]): Burbuja {
  return { ...mensaje, clave: String(mensaje.id), acciones: acciones ?? mensaje.acciones }
}

onMounted(async () => {
  try {
    const conversacion = await api.conversacion(id)
    mensajes.value = conversacion.map(mensaje => burbuja(mensaje))
  } catch {
    errorHistorial.value = true
  } finally {
    cargando.value = false
  }
})

watch(mensajes, () => {
  if (historial.value) historial.value.scrollTop = historial.value.scrollHeight
}, { flush: 'post' })

async function enviar() {
  const mensaje = texto.value.trim()
  if (!listo.value || enviando.value || !mensaje || mensaje.length > 1000) return

  enviando.value = true
  errorEnvio.value = false
  const previos = mensajes.value
  const entrada: Burbuja = { clave: 'deudor-local-' + previos.length, rol: 'deudor', texto: mensaje }
  mensajes.value = [...previos, entrada]
  try {
    const turno = await api.enviarMensaje(id, mensaje)
    mensajes.value = [...previos, entrada, burbuja(turno.respuesta, turno.acciones)]
    texto.value = ''
    emit('turno')
  } catch {
    mensajes.value = previos
    errorEnvio.value = true
  } finally {
    enviando.value = false
    await nextTick()
    if (!derivada) campoMensaje.value?.focus()
  }
}
</script>

<template>
  <section class="chat" aria-labelledby="titulo-chat">
    <header class="chat-cabecera">
      <h2 id="titulo-chat">{{ esDemo ? 'Conversación simulada' : 'Conversación por WhatsApp' }}</h2>
      <p v-if="puedeEditar" class="suave">Usted escribe como {{ nombre }} y responde el agente.</p>
      <p v-else class="suave">Historial en modo de solo lectura.</p>
    </header>
    <div
      ref="historial" class="chat-historial" role="log"
      aria-label="Mensajes de la conversación" aria-live="polite" tabindex="0"
    >
      <p v-if="cargando" class="suave" role="status">Cargando conversación…</p>
      <p v-else-if="errorHistorial" class="error" role="alert">No se pudo cargar la conversación.</p>
      <p v-else-if="!mensajes.length" class="suave">Todavía no hay mensajes en esta conversación.</p>
      <div v-for="mensaje in mensajes" :key="mensaje.clave" class="entrada" :data-rol="mensaje.rol">
        <div class="burbuja"><p>{{ mensaje.texto }}</p></div>
        <span v-if="mensaje.creado_en" class="meta">
          {{ roles[mensaje.rol] }}, <time :datetime="mensaje.creado_en">{{ formatoFechaHora(mensaje.creado_en) }}</time>
        </span>
        <ul v-if="mensaje.acciones?.length" aria-label="Lo que hizo el agente" class="acciones">
          <li v-for="(accion, indice) in mensaje.acciones" :key="indice" :data-accion="accion.tipo" :title="accion.detalle">
            {{ accionesTurno[accion.tipo] }}
          </li>
        </ul>
      </div>
      <p v-if="enviando" class="meta" role="status">El agente está escribiendo…</p>
    </div>
    <div class="chat-pie">
      <p v-if="derivada" id="aviso-derivacion" class="derivada" role="status">
        <strong>Conversación derivada a un ejecutivo</strong>
        <span class="suave">{{ avisoSistema }}</span>
      </p>
      <p v-if="errorEnvio" class="error" role="alert">No se pudo enviar. El texto sigue en el campo.</p>
      <div v-if="esDemo && listo" class="ejemplos" role="group" aria-label="Ejemplos de mensajes">
        <button v-for="ejemplo in ejemplos" :key="ejemplo.etiqueta" type="button" class="boton"
          :disabled="enviando" @click="usarEjemplo(ejemplo.mensaje)">{{ ejemplo.etiqueta }}</button>
      </div>
      <form v-if="puedeEditar" class="chat-formulario" @submit.prevent="enviar">
        <label for="mensaje">Mensaje del deudor</label>
        <div class="fila-envio">
          <textarea
            id="mensaje" ref="campoMensaje" v-model="texto" rows="1" maxlength="1000" required
            :disabled="!listo" :readonly="enviando"
            :aria-describedby="derivada ? 'aviso-derivacion' : undefined"
            @keydown.enter.exact.prevent="enviar"
          />
          <button class="boton boton-principal" type="submit" :disabled="!listo || enviando || !texto.trim()">
            Enviar
          </button>
        </div>
      </form>
    </div>
  </section>
</template>
