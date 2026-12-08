import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, resolve } from "node:path";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const repositoryRoot = resolve(scriptDirectory, "../..");

await build({
  entryPoints: [resolve(scriptDirectory, "composer-entry.mjs")],
  outfile: resolve(repositoryRoot, "vramd/web/composer-editor.bundle.js"),
  absWorkingDir: repositoryRoot,
  bundle: true,
  minify: true,
  platform: "browser",
  format: "iife",
  target: ["es2020"],
  legalComments: "inline",
  define: {
    "process.env.NODE_ENV": JSON.stringify("production"),
  },
});
