import path from 'node:path';
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import type { Plugin } from 'vite';
import { defineConfig } from 'vitest/config';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// Resolve bare package imports from ../tests/ui against frontend/node_modules
function resolveOutsideRootPackages(): Plugin {
  const virtualOrigin = path.resolve(__dirname, 'src/__vitest_origin__.ts');
  return {
    name: 'resolve-outside-root-packages',
    async resolveId(source, importer, options) {
      if (
        !importer ||
        source.startsWith('.') ||
        source.startsWith('/') ||
        source.startsWith('@/') ||
        source.startsWith('\0') ||
        source.startsWith('node:')
      ) {
        return null;
      }
      const normalizedImporter = path.resolve(importer);
      if (!normalizedImporter.startsWith(__dirname)) {
        return this.resolve(source, virtualOrigin, { ...options, skipSelf: true });
      }
      return null;
    },
  };
}

export default defineConfig({
  plugins: [react(), resolveOutsideRootPackages()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
    dedupe: ['react', 'react-dom', 'react-router-dom'],
  },
  server: {
    fs: {
      allow: ['..'],
    },
  },
  test: {
    environment: 'jsdom',
    globals: false,
    setupFiles: ['./src/test/setup.ts'],
    include: ['../tests/ui/**/*.test.{ts,tsx}', 'src/**/*.test.{ts,tsx}'],
    clearMocks: true,
    restoreMocks: true,
  },
});
