import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

const frontend = fileURLToPath(new URL("..", import.meta.url));

/** Kept apart from `npm test`, because these tests need Python and a database. See tests/README.md. */
export default defineConfig({
  root: frontend,
  resolve: { alias: { "@": frontend } },
  test: {
    include: ["contract-tests/**/*.test.ts"],
    globalSetup: "contract-tests/server.ts",
    // One database and one way to break it, so the files take turns.
    fileParallelism: false,
  },
});
