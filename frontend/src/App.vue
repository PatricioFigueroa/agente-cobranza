<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import { api, elegirRolDemo, ErrorApi, esDemo, guardarToken, type RolAcceso, type Salud, type Sesion } from './api'

const ruta = useRoute()
const contenido = ref<HTMLElement>()
const sesion = ref<Sesion>()
const credencial = ref('')
const acceso = ref<'cargando' | 'requerido' | 'error' | 'listo'>('cargando')
const errorAcceso = ref('')
const llm = ref<Salud['llm'] | 'consultando' | 'no disponible'>('consultando')
const puedeEditar = computed(() => sesion.value?.rol === 'operador')
const modos = {
  claude: 'Agente con Claude',
  guionado: 'Agente guionado, sin LLM',
  consultando: 'Consultando el agente',
  'no disponible': 'API no disponible',
}

async function comprobarAcceso(conCredencial = false) {
  acceso.value = 'cargando'
  errorAcceso.value = ''
  if (conCredencial) guardarToken(credencial.value)
  try {
    sesion.value = await api.sesion()
    acceso.value = 'listo'
  } catch (error) {
    guardarToken('')
    if (error instanceof ErrorApi && error.estado === 401) {
      acceso.value = 'requerido'
      if (conCredencial) errorAcceso.value = 'La credencial no es válida.'
    } else {
      acceso.value = 'error'
      errorAcceso.value = error instanceof ErrorApi && error.estado === 503
        ? 'La API no tiene el acceso configurado por completo.'
        : 'No se pudo comprobar el acceso a la API.'
    }
  } finally {
    credencial.value = ''
  }
}

function salir() {
  guardarToken('')
  sesion.value = undefined
  acceso.value = 'requerido'
  errorAcceso.value = ''
}

function cambiarRol(rol: RolAcceso) {
  elegirRolDemo(rol)
  if (sesion.value) sesion.value = { ...sesion.value, rol }
}

onMounted(() => {
  void comprobarAcceso()
  if (!esDemo) {
    void api.salud()
      .then(salud => { llm.value = salud.llm })
      .catch(() => { llm.value = 'no disponible' })
  }
})

watch(() => ruta.path, async () => {
  await nextTick()
  contenido.value?.focus({ preventScroll: true })
})
</script>

<template>
  <a class="salto" href="#contenido" @click.prevent="contenido?.focus()">Ir al contenido</a>
  <header class="banda">
    <div class="contenedor banda-interior">
      <RouterLink class="marca" to="/">
        <span class="marca-icono" aria-hidden="true">
          <span></span><span></span><span></span>
        </span>
        Agente de cobranza
      </RouterLink>
      <div class="sesion-cabecera">
        <p v-if="esDemo" class="modo modo-demo">Demo pública</p>
        <p v-else class="modo" role="status">{{ modos[llm] }}</p>
        <span v-if="sesion && !esDemo" class="rol">{{ puedeEditar ? 'Operador' : 'Solo lectura' }}</span>
        <button v-if="sesion?.autenticacion_requerida && !esDemo" class="salir" type="button" @click="salir">
          Cerrar sesión
        </button>
      </div>
    </div>
  </header>

  <main id="contenido" ref="contenido" class="contenedor contenido" tabindex="-1">
    <div v-if="esDemo" class="aviso-demo">
      <p><strong>Entorno simulado.</strong> Datos ficticios y cambios temporales que se borran al recargar.</p>
      <div v-if="sesion" class="selector-rol" role="group" aria-label="Rol de la demo">
        <button type="button" :aria-pressed="puedeEditar" @click="cambiarRol('operador')">Operador</button>
        <button type="button" :aria-pressed="!puedeEditar" @click="cambiarRol('lectura')">Solo lectura</button>
      </div>
    </div>

    <div v-if="acceso === 'requerido'" class="panel acceso">
      <h1>Acceso a cartera</h1>
      <p class="suave">Ingrese la credencial asignada a su rol.</p>
      <p v-if="errorAcceso" class="error" role="alert">{{ errorAcceso }}</p>
      <form @submit.prevent="comprobarAcceso(true)">
        <label for="credencial">Credencial de acceso</label>
        <input id="credencial" v-model="credencial" type="password" autocomplete="off" required />
        <button class="boton boton-principal" type="submit" :disabled="!credencial.trim()">Entrar</button>
      </form>
    </div>
    <div v-else-if="acceso === 'error'" class="panel acceso">
      <h1>Acceso no disponible</h1>
      <p class="error" role="alert">{{ errorAcceso }}</p>
      <button class="boton" type="button" @click="comprobarAcceso()">Reintentar</button>
    </div>
    <p v-else-if="acceso === 'cargando'" class="aviso" role="status">Comprobando acceso…</p>
    <RouterView v-else v-slot="{ Component, route }">
      <component :is="Component" v-if="Component" :key="route.path" :puede-editar="puedeEditar" />
      <template v-else>
        <h1>Página no encontrada</h1>
        <RouterLink to="/">Volver a cartera</RouterLink>
      </template>
    </RouterView>
  </main>
</template>
