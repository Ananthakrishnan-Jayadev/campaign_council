import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/approve': 'http://localhost:8001',
      '/events': 'http://localhost:8001',
      '/run': 'http://localhost:8001',
    },
  },
})
