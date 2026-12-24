import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const target = process.env.PDT_API || 'http://localhost:8000'
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': target,
      '/ws': { target: target.replace('http', 'ws'), ws: true },
    },
  },
  build: mode === 'demo'
    // offline demo: one classic script (opens from a file, no server), packed into one HTML by tools/pack_demo.py
    ? { outDir: 'build-demo', emptyOutDir: true, chunkSizeWarningLimit: 8000, modulePreload: false, assetsInlineLimit: 100000000,
        rollupOptions: { input: 'demo.html', output: { format: 'iife', inlineDynamicImports: true, entryFileNames: 'demo.js', assetFileNames: 'demo[extname]' } } }
    : { chunkSizeWarningLimit: 1600 },
}))
