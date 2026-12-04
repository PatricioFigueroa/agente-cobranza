<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type DeudorResumen, type EstadoDeuda } from './api'
import { estadosDeuda, formatoCLP } from './formato'

const ruta = useRoute()
const router = useRouter()
const deudores = ref<DeudorResumen[]>([])
const cargando = ref(true)
const error = ref(false)

const estados = Object.keys(estadosDeuda) as EstadoDeuda[]
const filtro = computed(() => estados.find(valor => valor === ruta.query.estado))
const visibles = computed(() => filtro.value ? deudores.value.filter(d => d.estado === filtro.value) : deudores.value)
const total = computed(() => deudores.value.reduce((suma, d) => suma + d.saldo_total, 0))
const grupos = computed(() => estados
  .map(estado => {
    const del_estado = deudores.value.filter(d => d.estado === estado)
    return { estado, cantidad: del_estado.length, saldo: del_estado.reduce((suma, d) => suma + d.saldo_total, 0) }
  })
  .filter(grupo => grupo.cantidad > 0))

// La cartera es pequeña: se carga entera una vez y el filtro se aplica aquí, para que la barra muestre siempre el total.
onMounted(async () => {
  try {
    deudores.value = await api.listarDeudores()
  } catch {
    error.value = true
  } finally {
    cargando.value = false
  }
})

function alternar(estado: EstadoDeuda) {
  void router.push({ name: 'cartera', query: { estado: filtro.value === estado ? undefined : estado } })
}

function abrirDeudor(id: number) {
  void router.push({ name: 'deudor', params: { id } })
}

function personas(cantidad: number) {
  return cantidad === 1 ? '1 deudor' : `${cantidad} deudores`
}
</script>

<template>
  <section aria-labelledby="titulo-cartera">
    <div class="cartera-cabecera">
      <h1 id="titulo-cartera">Cartera</h1>
      <p v-if="!cargando && !error" class="cartera-resumen">
        <strong>{{ formatoCLP(total) }}</strong> por cobrar entre {{ personas(deudores.length) }}.
        Elija un estado para filtrar.
      </p>
    </div>

    <p v-if="cargando" class="aviso" role="status">Cargando cartera…</p>
    <p v-else-if="error" class="aviso error" role="alert">No se pudo cargar la cartera. Revise que la API esté corriendo en el puerto 8000.</p>
    <p v-else-if="!deudores.length" class="aviso" role="status">La cartera está vacía. Cargue datos con <code>python -m app.seed</code>.</p>

    <template v-else>
      <div class="barra" aria-hidden="true" :data-filtro="filtro">
        <span
          v-for="grupo in grupos" :key="grupo.estado" :data-estado="grupo.estado"
          :data-activo="filtro === grupo.estado || undefined" :style="{ flexGrow: grupo.saldo }"
        />
      </div>
      <div class="leyenda" role="group" aria-label="Filtrar por estado">
        <button
          v-for="grupo in grupos" :key="grupo.estado" type="button" :data-estado="grupo.estado"
          :aria-pressed="filtro === grupo.estado" @click="alternar(grupo.estado)"
        >
          <span class="estado">{{ estadosDeuda[grupo.estado] }}</span>
          <span class="monto">{{ formatoCLP(grupo.saldo) }}</span>
          <span class="suave">{{ personas(grupo.cantidad) }}</span>
        </button>
      </div>

      <div class="tabla-scroll">
        <table class="cartera" aria-labelledby="titulo-cartera">
          <thead>
            <tr>
              <th scope="col">Titular</th>
              <th scope="col">RUT</th>
              <th scope="col">Estado</th>
              <th scope="col" class="numero">Mora máxima</th>
              <th scope="col" class="numero">Saldo</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="deudor in visibles" :key="deudor.id" @click="abrirDeudor(deudor.id)">
              <th scope="row">
                <RouterLink :to="{ name: 'deudor', params: { id: deudor.id } }" @click.stop>{{ deudor.nombre }}</RouterLink>
              </th>
              <td class="suave">{{ deudor.rut }}</td>
              <td><span class="estado" :data-estado="deudor.estado">{{ estadosDeuda[deudor.estado] }}</span></td>
              <td class="numero">{{ deudor.dias_mora_max ? `${deudor.dias_mora_max} días` : '—' }}</td>
              <td class="numero fuerte">{{ formatoCLP(deudor.saldo_total) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
