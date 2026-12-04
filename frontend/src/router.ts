import type { RouteRecordRaw } from 'vue-router'
import Cartera from './Cartera.vue'
import Deudor from './Deudor.vue'

export const rutas: RouteRecordRaw[] = [
  { path: '/', name: 'cartera', component: Cartera },
  {
    path: '/deudores/:id',
    name: 'deudor',
    component: Deudor,
    props: ruta => ({ id: Number(ruta.params.id) }),
  },
]
