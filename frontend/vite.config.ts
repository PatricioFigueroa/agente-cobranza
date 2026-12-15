import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig(({ mode }) => ({
  base: mode === 'demo' ? './' : '/',
  plugins: [vue()],
  build: { outDir: mode === 'demo' ? 'dist-demo' : 'dist' },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
}))
