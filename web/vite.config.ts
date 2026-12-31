import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 2000, // it comes from the same machine
    assetsInlineLimit: 0, // the website only allows files of its own, and what is written into another one isn't
    ...mode === 'review' && { rolldownOptions: { input: 'review.html' } }, // otherwise it's index.html, the website
  },
  test: { include: ['{src,draw}/**/*.test.{ts,tsx}'], environment: 'jsdom', setupFiles: ['./src/test-setup.ts'], css: false },
}))
