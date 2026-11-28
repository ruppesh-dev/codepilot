import { fileURLToPath, URL } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: Vite serves the React app and proxies /api to the FastAPI backend.
// Prod: FastAPI serves the built app from frontend/dist on one port.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    // The code editor (Monaco) is one lazily-loaded chunk that only the candidate workspace downloads.
    chunkSizeWarningLimit: 3500,
  },
  server: {
    host: true, // listen on 0.0.0.0 so candidate VMs can open http://<this-host>:5173
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.API_URL || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
