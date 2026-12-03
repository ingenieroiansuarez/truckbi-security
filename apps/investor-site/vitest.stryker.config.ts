import { defineConfig } from "vitest/config";

// Stryker solo corre los unitarios: tests/artifacts revisa archivos generados (los PDF), que no cambian con un
// mutante, y dentro de Stryker las fuentes instrumentadas cambian su huella.
export default defineConfig({
  test: {
    include: ["tests/unit/**/*.test.ts"],
  },
});
