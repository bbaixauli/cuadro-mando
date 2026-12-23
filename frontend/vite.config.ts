import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const apiTarget = process.env.VITE_API_TARGET ?? 'http://localhost:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // En desarrollo, la API se sirve desde el backend local (uv run cuadro-mando-api).
    proxy: {
      '/api': apiTarget,
      '/health': apiTarget,
    },
  },
  build: {
    rolldownOptions: {
      output: {
        // Dependencias en chunks separados: se cachean entre despliegues.
        codeSplitting: {
          groups: [
            {
              name: 'react',
              test: /node_modules[\\/](react|react-dom|react-router|scheduler)[\\/]/,
            },
            { name: 'mantine', test: /node_modules[\\/]@mantine[\\/]/ },
            {
              name: 'codemirror',
              test: /node_modules[\\/](@codemirror|@lezer|@uiw|crelt|style-mod|w3c-keyname)[\\/]/,
            },
            {
              // Gráficos, Markdown y la rejilla del editor: solo al abrir un cuadro de mando.
              name: 'charts',
              test: /node_modules[\\/](echarts|zrender|@tanstack[\\/](react-table|table-core|react-store|store)|react-markdown|react-grid-layout|react-draggable|react-resizable|clsx|fast-equals|remark-.*|rehype-.*|micromark.*|mdast-.*|hast-.*|unified|unist-.*|vfile.*)[\\/]/,
            },
            { name: 'vendor', test: /node_modules[\\/]/ },
          ],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    // Las pruebas de pantallas completas con user-event tardan más con cobertura en CI.
    testTimeout: 20_000,
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      exclude: [
        'src/**/*.test.{ts,tsx}',
        'src/test/**',
        'src/main.tsx',
        'src/api/schema.d.ts',
        'src/**/*.d.ts',
      ],
      reporter: ['text', 'html', 'lcov'],
    },
  },
})
