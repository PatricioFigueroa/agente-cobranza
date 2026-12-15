<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, type DeudorResumen, type EstadoDeuda, type ResumenCartera } from './api'
import InformeCartera from './components/InformeCartera.vue'
import { estadosDeuda, formatoCLP } from './formato'

defineProps<{ puedeEditar: boolean }>()

const ruta = useRoute()
const router = useRouter()
const deudores = ref<DeudorResumen[]>([])
const resumen = ref<ResumenCartera>()
const cargando = ref(true)
const error = ref(false)
const errorResumen = ref(false)
const busqueda = ref('')
let solicitud: AbortController | undefined

const estados = Object.keys(estadosDeuda) as EstadoDeuda[]
const filtro = computed(() => estados.find(valor => valor === ruta.query.estado))
const visibles = computed(() => {
  const texto = normalizar(busqueda.value.trim())
  return deudores.value.filter(item =>
    (!filtro.value || item.estado === filtro.value)
    && (!texto || normalizar(item.nombre).includes(texto) || normalizar(item.rut).includes(texto)),
  )
})
const total = computed(() => resumen.value?.saldo_total ?? deudores.value.reduce((suma, item) => suma + item.saldo_total, 0))
const grupos = computed(() => estados.map(estado => ({
  estado,
  cantidad: resumen.value?.deudores_por_estado[estado] ?? deudores.value.filter(item => item.estado === estado).length,
})))

function normalizar(valor: string) {
  return valor.toLocaleLowerCase('es-CL').normalize('NFD').replace(/\p{Diacritic}/gu, '')
}

async function cargar() {
  solicitud?.abort()
  const actual = new AbortController()
  solicitud = actual
  cargando.value = true
  error.value = false
  errorResumen.value = false
  const [lista, indicadores] = await Promise.allSettled([
    api.listarDeudores(undefined, actual.signal),
    api.resumen(),
  ])
  if (actual.signal.aborted) return
  if (lista.status === 'fulfilled') deudores.value = lista.value
  else error.value = true
  if (indicadores.status === 'fulfilled') resumen.value = indicadores.value
  else errorResumen.value = true
  cargando.value = false
}

onMounted(cargar)
onBeforeUnmount(() => solicitud?.abort())

function alternar(estado?: EstadoDeuda) {
  void router.push({ name: 'cartera', query: { ...ruta.query, estado: filtro.value === estado ? undefined : estado } })
}

function abrirDeudor(id: number) {
  void router.push({ name: 'deudor', params: { id } })
}

function iniciales(nombre: string) {
  return nombre.trim().split(/\s+/).slice(0, 2).map(palabra => palabra[0]).join('').toLocaleUpperCase('es-CL')
}
</script>

<template>
  <section aria-labelledby="titulo-cartera">
    <header class="cartera-cabecera">
      <h1 id="titulo-cartera">Cartera de cobranza</h1>
      <p class="suave">Consulte los saldos, el estado de cada titular y el historial de cobranza.</p>
    </header>

    <p v-if="cargando" class="panel aviso" role="status">Cargando cartera…</p>
    <div v-else-if="error" class="panel aviso">
      <p class="error" role="alert">No se pudo cargar la cartera.</p>
      <button class="boton" type="button" @click="cargar">Reintentar</button>
    </div>
    <template v-else>
      <dl class="indicadores" aria-label="Indicadores de cartera">
        <div class="indicador indicador-saldo"><dt>Saldo de cartera</dt><dd>{{ formatoCLP(total) }}</dd></div>
        <div class="indicador"><dt>Titulares</dt><dd>{{ resumen?.total_deudores ?? deudores.length }}</dd></div>
        <div v-if="resumen" class="indicador"><dt>Promesas vigentes</dt><dd>{{ resumen.promesas_vigentes }}</dd></div>
        <div v-if="resumen" class="indicador"><dt>Conversaciones derivadas</dt><dd>{{ resumen.derivadas }}</dd></div>
      </dl>
      <p v-if="errorResumen" class="aviso-indicadores suave" role="status">Algunos indicadores no se pudieron cargar.</p>

      <section class="panel distribucion" aria-labelledby="titulo-estados">
        <div class="panel-cabecera">
          <h2 id="titulo-estados">Titulares por estado</h2>
          <button v-if="filtro" type="button" class="boton boton-texto" @click="alternar()">Quitar filtro</button>
        </div>
        <div v-if="deudores.length" class="barra" aria-hidden="true" :data-filtro="filtro">
          <span
            v-for="grupo in grupos.filter(item => item.cantidad)" :key="grupo.estado" :data-estado="grupo.estado"
            :data-activo="filtro === grupo.estado || undefined" :style="{ flexGrow: grupo.cantidad }"
          />
        </div>
        <div class="leyenda" role="group" aria-label="Filtrar cuentas por estado">
          <button
            v-for="grupo in grupos" :key="grupo.estado" type="button" :data-estado="grupo.estado"
            :aria-pressed="filtro === grupo.estado" @click="alternar(grupo.estado)"
          >
            <span class="estado">{{ estadosDeuda[grupo.estado] }}</span>
            <span class="monto" :aria-label="grupo.cantidad + ' titulares'">{{ grupo.cantidad }}</span>
          </button>
        </div>
      </section>

      <InformeCartera v-if="resumen?.informes_disponibles" :puede-editar="puedeEditar" />

      <section class="panel cartera-panel" aria-labelledby="titulo-cuentas">
        <div class="panel-cabecera cartera-controles">
          <div>
            <h2 id="titulo-cuentas">Titulares</h2>
            <p class="suave" role="status">{{ visibles.length }} de {{ deudores.length }} titulares</p>
          </div>
          <div v-if="deudores.length" class="busqueda">
            <label for="buscar-titular">Buscar titular</label>
            <input id="buscar-titular" v-model="busqueda" type="search" placeholder="Nombre o RUT" />
          </div>
        </div>

        <p v-if="!deudores.length" class="aviso suave">La cartera está vacía.</p>
        <p v-else-if="!visibles.length" class="aviso suave">No hay titulares que coincidan con la búsqueda o el estado seleccionado.</p>
        <table v-else class="cartera" aria-labelledby="titulo-cuentas">
          <thead>
            <tr>
              <th scope="col">Titular</th>
              <th scope="col" class="columna-escritorio">RUT</th>
              <th scope="col">Estado</th>
              <th scope="col" class="numero columna-escritorio">Mora máxima</th>
              <th scope="col" class="numero">Saldo</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="deudor in visibles" :key="deudor.id" @click="abrirDeudor(deudor.id)">
              <th scope="row">
                <div class="titular">
                  <span class="avatar" aria-hidden="true">{{ iniciales(deudor.nombre) }}</span>
                  <div>
                    <RouterLink :to="{ name: 'deudor', params: { id: deudor.id } }" @click.stop>{{ deudor.nombre }}</RouterLink>
                    <span class="columna-movil suave">{{ deudor.rut }}</span>
                  </div>
                </div>
              </th>
              <td class="suave columna-escritorio">{{ deudor.rut }}</td>
              <td>
                <span class="estado etiqueta" :data-estado="deudor.estado">{{ estadosDeuda[deudor.estado] }}</span>
                <span v-if="deudor.dias_mora_max" class="columna-movil suave">{{ deudor.dias_mora_max }} días de mora</span>
              </td>
              <td class="numero columna-escritorio">{{ deudor.dias_mora_max ? `${deudor.dias_mora_max} días` : '—' }}</td>
              <td class="numero fuerte">{{ formatoCLP(deudor.saldo_total) }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </section>
</template>
