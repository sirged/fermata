import { alphaTab } from "@coderline/alphatab-vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig } from "vite";

// Svelte compiler warnings fail the build, since a printed one gets ignored. Silence one
// at its site, with `untrack(...)` or a `<!-- svelte-ignore ... -->` and a reason.
function failOnSvelteWarnings(warning, defaultHandler) {
  // A dependency's compiled Svelte is not ours to fix.
  if (warning.filename && warning.filename.includes("node_modules")) {
    defaultHandler?.(warning);
    return;
  }
  const where = warning.filename
    ? `${warning.filename}${warning.start ? `:${warning.start.line}:${warning.start.column}` : ""}`
    : "unknown file";
  throw new Error(
    `Svelte compiler warning treated as an error (see vite.config.js for why):\n` +
      `  ${where}\n  [${warning.code}] ${warning.message}\n` +
      `Fix it, or silence it at the site with a reason - not by exempting the code here.`,
  );
}

export default defineConfig({
  // alphaTab() bundles its worker and worklet and copies its font and
  // soundfont into public/ (paths in src/lib/render/config.js).
  plugins: [svelte({ onwarn: failOnSvelteWarnings }), alphaTab()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          // pdf.js in a named chunk, so scripts/check-assets.mjs can check the
          // entry never loads it.
          groups: [{ name: "pdfjs", test: /[\\/]node_modules[\\/]pdfjs-dist[\\/]/ }],
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": "http://localhost:8080",
    },
  },
});
