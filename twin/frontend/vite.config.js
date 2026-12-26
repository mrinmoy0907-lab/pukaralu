import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import fs from 'node:fs'
import path from 'node:path'

// Draco and Basis (KTX2) decoders for compressed 3D Tiles / glTF – shipped with the portal so they work offline
const decoders = () => ({
  name: 'pdt-decoders',
  writeBundle(opts) {
    const libs = path.resolve('node_modules/three/examples/jsm/libs')
    for (const [dir, files] of [['draco', ['draco_decoder.js', 'draco_decoder.wasm', 'draco_wasm_wrapper.js']], ['basis', ['basis_transcoder.js', 'basis_transcoder.wasm']]]) {
      const out = path.join(opts.dir, 'decoders', dir)
      fs.mkdirSync(out, { recursive: true })
      for (const f of files) fs.copyFileSync(path.join(libs, dir, f), path.join(out, f))
    }
  },
})

const target = process.env.PDT_API || 'http://localhost:8000'
export default defineConfig(({ mode }) => ({
  plugins: [react(), decoders()],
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
