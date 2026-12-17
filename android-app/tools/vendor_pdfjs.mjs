// Copy the pdf.js browser build + worker out of node_modules into www/vendor/
// so the PWA/APK works fully offline (CV text extraction happens on-device).
// Run after `npm install` (npm run vendor:pdfjs). The copied files are
// tracked in git on purpose - node_modules itself is not.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
const pkgDir = dirname(require.resolve("pdfjs-dist/package.json"));
const files = ["build/pdf.min.mjs", "build/pdf.worker.min.mjs"];
const outDir = join(process.cwd(), "www", "vendor");
mkdirSync(outDir, { recursive: true });
for (const f of files) {
  const src = join(pkgDir, f);
  if (!existsSync(src)) throw new Error(`Missing ${src} - run npm install first`);
  const dest = join(outDir, f.split("/").pop());
  copyFileSync(src, dest);
  console.log(`${src} -> ${dest}`);
}
