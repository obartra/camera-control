import { build } from "esbuild";
import { copyFile } from "node:fs/promises";
await build({
  entryPoints: ["ui/components.js"],
  bundle: true,
  format: "esm",
  minify: true,
  target: ["es2022"],
  outfile: "camera_control/static/components.js",
  legalComments: "eof",
});
await build({
  entryPoints: ["ui/icons.js"],
  bundle: true,
  format: "esm",
  minify: true,
  target: ["es2022"],
  outfile: "camera_control/static/icons.js",
  legalComments: "eof",
});
for (const [from, to] of [
  ["node_modules/hls.js/dist/hls.light.min.js", "hls.light.min.js"],
  ["node_modules/hls.js/LICENSE", "hls-LICENSE.txt"],
  ["node_modules/lucide/LICENSE", "icons-LICENSE.txt"],
  ["node_modules/@awesome.me/webawesome/LICENSE.md", "components-LICENSE.txt"],
])
  await copyFile(from, `camera_control/static/${to}`);
