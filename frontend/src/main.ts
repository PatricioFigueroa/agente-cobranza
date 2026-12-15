import { createApp } from 'vue'
import { createRouter, createWebHashHistory, createWebHistory } from 'vue-router'
import '@fontsource-variable/schibsted-grotesk'
import './style.css'
import App from './App.vue'
import { rutas } from './router'
import { esDemo } from './api'

const router = createRouter({
  history: esDemo ? createWebHashHistory() : createWebHistory(),
  routes: rutas,
  scrollBehavior: () => ({ top: 0 }),
})

createApp(App).use(router).mount('#app')
