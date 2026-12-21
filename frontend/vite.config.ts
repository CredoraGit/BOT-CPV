import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// The API to use with `npm run dev`. API_URL=http://127.0.0.1:8090 uses the running Docker copy.
const api = process.env.API_URL ?? 'http://127.0.0.1:8000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // Keep every asset a separate file, so the security policy can forbid embedded ones.
  build: { assetsInlineLimit: 0 },
  server: { proxy: { '/api': api, '/health': api } },
  test: { environment: 'jsdom', setupFiles: './src/test/setup.ts', testTimeout: 60_000 },
});
