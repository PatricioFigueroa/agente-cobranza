<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { api, ErrorApi, type Informe } from '../api'
import { formatoCLP } from '../formato'

const props = defineProps<{ puedeEditar: boolean }>()
const informe = ref<Informe>()
const generando = ref(false)
const error = ref('')
let consulta: AbortController | undefined
let reintento: ReturnType<typeof setTimeout> | undefined

function programar(id: string) {
  reintento = setTimeout(() => { void consultar(id) }, 1000)
}

async function consultar(id: string) {
  consulta?.abort()
  const actual = new AbortController()
  consulta = actual
  try {
    const resultado = await api.informe(id, actual.signal)
    if (actual.signal.aborted) return
    informe.value = resultado
    if (resultado.estado === 'pendiente') programar(id)
  } catch (fallo) {
    if (actual.signal.aborted) return
    if (fallo instanceof ErrorApi && fallo.estado === 404) {
      informe.value = undefined
      error.value = 'El informe venció o ya no está disponible.'
    } else {
      error.value = 'No se pudo consultar el estado del informe.'
    }
  }
}

async function generar() {
  if (!props.puedeEditar || generando.value || informe.value?.estado === 'pendiente') return
  generando.value = true
  error.value = ''
  const trabajo = new AbortController()
  consulta = trabajo
  try {
    const resultado = await api.crearInforme()
    if (trabajo.signal.aborted) return
    informe.value = resultado
    if (resultado.estado === 'pendiente') programar(resultado.id)
  } catch {
    if (!trabajo.signal.aborted) error.value = 'No se pudo solicitar el informe.'
  } finally {
    if (!trabajo.signal.aborted) generando.value = false
  }
}

function reintentar() {
  error.value = ''
  if (informe.value) void consultar(informe.value.id)
}

onBeforeUnmount(() => {
  consulta?.abort()
  clearTimeout(reintento)
})
</script>

<template>
  <section class="panel informes" aria-labelledby="titulo-informes">
    <div class="panel-cabecera">
      <div>
        <h2 id="titulo-informes">Informe de cartera</h2>
        <p class="suave">Genere un resumen de indicadores en segundo plano.</p>
      </div>
      <button
        v-if="puedeEditar" type="button" class="boton"
        :disabled="generando || informe?.estado === 'pendiente'" @click="generar"
      >Generar informe</button>
    </div>

    <p v-if="generando" class="suave" role="status">Solicitando informe…</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <button v-if="error && informe?.estado === 'pendiente'" class="boton" type="button" @click="reintentar">
      Consultar estado
    </button>
    <template v-if="informe">
      <p v-if="informe.estado === 'pendiente' && !error" class="suave" role="status">Informe en preparación…</p>
      <p v-else-if="informe.estado === 'fallido'" class="error" role="alert">El informe falló. Un operador puede generar otro.</p>
      <template v-else-if="informe.resumen">
        <p class="confirmacion" role="status">Informe listo</p>
        <dl class="informe-cifras">
          <div><dt>Titulares</dt><dd>{{ informe.resumen.total_deudores }}</dd></div>
          <div><dt>Saldo</dt><dd>{{ formatoCLP(informe.resumen.saldo_total) }}</dd></div>
          <div><dt>Gestiones</dt><dd>{{ informe.resumen.gestiones }}</dd></div>
          <div><dt>Conversaciones derivadas</dt><dd>{{ informe.resumen.derivadas }}</dd></div>
          <div><dt>Promesas vigentes</dt><dd>{{ informe.resumen.promesas_vigentes }}</dd></div>
        </dl>
      </template>
    </template>
    <p v-else-if="!puedeEditar" class="suave">Solo los operadores pueden solicitar informes.</p>
  </section>
</template>
