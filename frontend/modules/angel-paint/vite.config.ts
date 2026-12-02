import { resolve } from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from 'tailwindcss'
import autoprefixer from 'autoprefixer'
import svgr from 'vite-plugin-svgr'

export default defineConfig({
  base: '/angel-paint/app/',
  publicDir: resolve(__dirname, 'public'),
  optimizeDeps: { esbuildOptions: { supported: { bigint: true } } },
  plugins: [react(), svgr()],
  resolve: { alias: { '@': resolve(__dirname, 'src') } },
  css: { postcss: { plugins: [tailwindcss, autoprefixer] } },
  build: {
    outDir: resolve(__dirname, '../../public/angel-paint/app'),
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      output: {
        manualChunks: {
          fabric: ['fabric'],
          'react-vendor': ['react', 'react-dom'],
          'canvas-libs': ['roughjs', 'gradient-parser'],
          'board-store': ['idb-keyval', 'zustand', 'immer']
        }
      }
    }
  },
  server: { host: '127.0.0.1', port: 5175, strictPort: true }
})
