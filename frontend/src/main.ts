import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import '@fontsource-variable/schibsted-grotesk'
import './style.css'
import App from './App.vue'
import { rutas } from './router'

const router = createRouter({ history: createWebHistory(), routes: rutas })

createApp(App).use(router).mount('#app')
