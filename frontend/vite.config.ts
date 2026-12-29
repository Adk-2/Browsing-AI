import { defineConfig } from 'vite';

export default defineConfig({
  server: {
    host: '127.0.0.1', port: 5173, strictPort: true,
    // Keep Host and Origin intact. Cross-origin callers still fail at FastAPI.
    proxy: Object.fromEntries(['/research', '/health', '/tasks', '/jobs'].map(path =>
      [path, { target: 'http://127.0.0.1:8000', changeOrigin: false }]))
  },
  preview: { host: '127.0.0.1' },
  build: { sourcemap: false }
});
