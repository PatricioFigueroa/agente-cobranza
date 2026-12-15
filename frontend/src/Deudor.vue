<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { api, ErrorApi, esDemo, type Canal, type DeudorDetalle } from './api'
import Conversacion from './components/Conversacion.vue'
import { canales, estadosDeuda, estadosPromesa, formatoCLP, formatoFecha, formatoFechaHora } from './formato'

const props = defineProps<{ id: number; puedeEditar: boolean }>()
const detalle = ref<DeudorDetalle>()
const errorDetalle = ref('')
const canalEnCurso = ref<Canal>()
const bloqueo = ref('')
const errorGestion = ref('')
const gestionRegistrada = ref('')
const opciones = Object.keys(canales) as Canal[]
const montoEjemplo = computed(() => {
  const deuda = detalle.value?.deudas[0]
  return deuda ? Math.min(deuda.cuota_minima, deuda.saldo) : 0
})
let carga: AbortController | undefined

async function cargarDetalle() {
  if (!Number.isSafeInteger(props.id) || props.id < 1) {
    errorDetalle.value = 'No se encontró al deudor.'
    return
  }

  carga?.abort()
  const solicitud = new AbortController()
  carga = solicitud
  errorDetalle.value = ''
  try {
    const resultado = await api.detalle(props.id, solicitud.signal)
    if (!solicitud.signal.aborted) detalle.value = resultado
  } catch (error) {
    if (solicitud.signal.aborted) return
    if (detalle.value) {
      errorDetalle.value = 'No se pudo actualizar la ficha. Se muestran los últimos datos cargados.'
    } else {
      errorDetalle.value = error instanceof ErrorApi && error.estado === 404
        ? 'No se encontró al deudor.'
        : 'No se pudo cargar la ficha del deudor.'
    }
  }
}

async function registrarGestion(canal: Canal) {
  if (!props.puedeEditar || canalEnCurso.value) return
  canalEnCurso.value = canal
  bloqueo.value = ''
  errorGestion.value = ''
  gestionRegistrada.value = ''
  try {
    await api.registrarGestion(props.id, canal)
    gestionRegistrada.value = `${canales[canal]} registrada.`
    if (!carga?.signal.aborted) void cargarDetalle()
  } catch (error) {
    if (error instanceof ErrorApi && error.estado === 409) {
      bloqueo.value = error.bloqueo?.motivo ?? 'La API no entregó el motivo del bloqueo.'
    } else {
      errorGestion.value = error instanceof ErrorApi && error.estado === 403
        ? 'Su rol no permite registrar gestiones.'
        : 'No se pudo confirmar el registro de la gestión.'
    }
  } finally {
    canalEnCurso.value = undefined
  }
}

function nombreDeuda(deudaId: number) {
  const deuda = detalle.value?.deudas.find(item => item.id === deudaId)
  return deuda ? `${deuda.acreedor}, ${deuda.producto.toLocaleLowerCase('es-CL')}` : `Deuda n.º ${deudaId}`
}

onMounted(cargarDetalle)
onBeforeUnmount(() => carga?.abort())
</script>

<template>
  <RouterLink class="volver" to="/"><span aria-hidden="true">←</span> Volver a la cartera</RouterLink>
  <p v-if="errorDetalle" class="error" role="alert">{{ errorDetalle }}</p>

  <template v-if="detalle">
    <header class="panel ficha-cabecera">
      <div class="identidad">
        <h1>{{ detalle.nombre }}</h1>
        <dl>
          <div><dt>RUT</dt><dd>{{ detalle.rut }}</dd></div>
          <div><dt>Teléfono</dt><dd>{{ detalle.telefono }}</dd></div>
          <div><dt>Estado</dt><dd><span class="estado etiqueta" :data-estado="detalle.estado">{{ estadosDeuda[detalle.estado] }}</span></dd></div>
        </dl>
      </div>
      <div class="total">
        <span class="cifra">{{ formatoCLP(detalle.saldo_total) }}</span>
        <span class="suave">saldo total{{ detalle.dias_mora_max ? `, ${detalle.dias_mora_max} días de mora máxima` : '' }}</span>
      </div>
    </header>

    <div class="ficha">
      <div class="ficha-datos">
        <section class="panel bloque" aria-labelledby="deudas">
          <h2 id="deudas">Deudas</h2>
          <p v-if="!detalle.deudas.length" class="suave">No tiene deudas registradas.</p>
          <div v-else class="tabla-scroll" role="region" aria-label="Detalle de deudas" tabindex="0">
            <table>
              <thead>
                <tr>
                  <th scope="col">Acreedor</th>
                  <th scope="col">Estado</th>
                  <th scope="col">Vence</th>
                  <th scope="col" class="numero">Cuota mínima</th>
                  <th scope="col" class="numero">Saldo</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="deuda in detalle.deudas" :key="deuda.id">
                  <th scope="row" class="deuda-nombre">
                    <span>{{ deuda.acreedor }}</span>
                    <span class="suave">{{ deuda.producto }}</span>
                  </th>
                  <td>
                    <span class="estado" :data-estado="deuda.estado">{{ estadosDeuda[deuda.estado] }}</span>
                    <span v-if="deuda.dias_mora" class="suave">, {{ deuda.dias_mora }} días</span>
                  </td>
                  <td><time :datetime="deuda.vencimiento">{{ formatoFecha(deuda.vencimiento) }}</time></td>
                  <td class="numero">{{ formatoCLP(deuda.cuota_minima) }}</td>
                  <td class="numero fuerte">{{ formatoCLP(deuda.saldo) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel bloque" aria-labelledby="gestiones">
          <h2 id="gestiones">Gestiones de cobranza</h2>
          <template v-if="puedeEditar">
            <p class="suave">{{ esDemo ? 'Simule el registro de un contacto. Pruebe repetir una llamada para ver el bloqueo.' : 'Registre un contacto por canal. La API comprueba los límites de la gestión.' }}</p>
            <div class="canales" role="group" aria-label="Registrar gestión por canal">
              <button
                v-for="canal in opciones" :key="canal" type="button" class="boton"
                :disabled="Boolean(canalEnCurso)"
                :aria-label="'Registrar gestión por ' + canales[canal].toLocaleLowerCase('es-CL')"
                @click="registrarGestion(canal)"
              >{{ canales[canal] }}</button>
            </div>
          </template>
          <p v-else class="suave">Solo los operadores pueden registrar gestiones.</p>
          <div v-if="bloqueo" class="bloqueo" role="alert">
            <strong>Gestión bloqueada.</strong> {{ bloqueo }}
          </div>
          <p v-if="errorGestion" class="error" role="alert">{{ errorGestion }}</p>
          <p class="confirmacion" role="status">{{ canalEnCurso ? 'Registrando gestión…' : gestionRegistrada }}</p>
          <p v-if="!detalle.gestiones.length" class="suave">Sin contactos en el historial.</p>
          <ul v-else class="registro" aria-label="Historial de gestiones">
            <li v-for="gestion in detalle.gestiones" :key="gestion.id">
              <strong>{{ canales[gestion.canal] }}</strong>
              <span class="suave">{{ gestion.resultado }}</span>
              <time :datetime="gestion.creada_en">{{ formatoFechaHora(gestion.creada_en) }}</time>
            </li>
          </ul>
        </section>

        <section class="panel bloque" aria-labelledby="promesas">
          <h2 id="promesas">Promesas de pago</h2>
          <p v-if="!detalle.promesas.length" class="suave">El titular no ha comprometido pagos.</p>
          <ul v-else class="registro">
            <li v-for="promesa in detalle.promesas" :key="promesa.id">
              <strong>{{ formatoCLP(promesa.monto) }}</strong>
              <span>{{ nombreDeuda(promesa.deuda_id) }}</span>
              <span class="suave">{{ estadosPromesa[promesa.estado] }}</span>
              <time :datetime="promesa.fecha_compromiso">para el {{ formatoFecha(promesa.fecha_compromiso) }}</time>
            </li>
          </ul>
        </section>

        <section class="panel bloque" aria-labelledby="links">
          <h2 id="links">Enlaces de pago</h2>
          <p v-if="esDemo" class="suave">Importes simulados para explorar la ficha.</p>
          <p v-if="!detalle.links.length" class="suave">El agente aún no ha generado enlaces.</p>
          <ul v-else class="registro">
            <li v-for="link in detalle.links" :key="link.id">
              <strong v-if="esDemo">Pago simulado de {{ formatoCLP(link.monto) }}</strong>
              <a v-else :href="link.url">Pagar {{ formatoCLP(link.monto) }}</a>
              <span>{{ nombreDeuda(link.deuda_id) }}</span>
              <time :datetime="link.creado_en">{{ formatoFechaHora(link.creado_en) }}</time>
            </li>
          </ul>
        </section>
      </div>

      <Conversacion
        :id="id" :nombre="detalle.nombre" :derivada="detalle.derivada" :puede-editar="puedeEditar"
        :monto-ejemplo="montoEjemplo" @turno="cargarDetalle"
      />
    </div>
  </template>
  <p v-else-if="!errorDetalle" role="status">Cargando ficha…</p>
</template>
