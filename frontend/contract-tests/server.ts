import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import type { TestProject } from "vitest/node";

declare module "vitest" {
  interface ProvidedContext {
    apiUrl: string;
  }
}

const SCRIPT = fileURLToPath(new URL("../../tests/contract/serve.py", import.meta.url));

/** Starts the real backend, and stops it after the last test. */
export default async function setup(project: TestProject) {
  if (!process.env.TEST_DATABASE_URL)
    throw new Error("Set TEST_DATABASE_URL to a local, migrated database. See tests/README.md.");

  const server = spawn(process.env.CONTRACT_PYTHON ?? "python", [SCRIPT], { stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  server.stderr.on("data", (chunk) => { log += chunk; });
  const port = await new Promise<string>((resolve, reject) => {
    let output = "";
    server.stdout.on("data", (chunk) => {
      output += chunk;
      const found = /^PORT (\d+)$/m.exec(output);
      if (found) resolve(found[1]);
    });
    server.on("error", reject);
    server.on("exit", (code) => reject(new Error(`The backend stopped with code ${code}.\n${log}`)));
  });
  project.provide("apiUrl", `http://127.0.0.1:${port}`);

  return () =>
    new Promise<void>((resolve) => {
      server.once("exit", () => resolve());
      server.kill();
    });
}
