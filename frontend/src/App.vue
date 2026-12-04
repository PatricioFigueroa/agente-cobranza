<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { api, type Salud } from './api'

const ruta = useRoute()
const contenido = ref<HTMLElement>()
const llm = ref<Salud['llm'] | 'consultando' | 'no disponible'>('consultando')
const modos = {
  claude: 'Agente con Claude',
  guionado: 'Agente guionado, sin LLM',
  consultando: 'Consultando el agente',
  'no disponible': 'API no disponible',
}

onMounted(async () => {
  try {
    llm.value = (await api.salud()).llm
  } catch {
    llm.value = 'no disponible'
  }
})

watch(() => ruta.path, async () => {
  await nextTick()
  contenido.value?.focus()
})
</script>

<template>
  <a class="salto" href="#contenido">Ir al contenido</a>
  <header class="banda">
    <div class="contenedor banda-interior">
      <RouterLink class="marca" to="/">Agente de cobranza</RouterLink>
      <p class="modo" role="status">{{ modos[llm] }}. Datos ficticios.</p>
    </div>
  </header>

  <main id="contenido" ref="contenido" class="contenedor contenido" tabindex="-1">
    <RouterView v-slot="{ Component, route }">
      <component :is="Component" v-if="Component" :key="route.path" />
      <template v-else>
        <h1>Página no encontrada</h1>
        <RouterLink to="/">Volver a cartera</RouterLink>
      </template>
    </RouterView>
  </main>
</template>
