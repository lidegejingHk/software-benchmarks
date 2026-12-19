// A small checker for trusted, locally generated Vite manifests.
import { readFileSync, statSync } from "node:fs";
import { join } from "node:path";

type Chunk = { file: string; css?: string[]; assets?: string[] };
const dist = process.argv[2] ?? "dist";
const manifest: Record<string, Chunk> = JSON.parse(
  readFileSync(join(dist, ".vite", "manifest.json"), "utf8")
);
const files = new Set<string>();
for (const chunk of Object.values(manifest)) {
  files.add(chunk.file);
  for (const path of chunk.css ?? []) files.add(path);
  for (const path of chunk.assets ?? []) files.add(path);
}
const missing = [...files].filter(
  path => !statSync(join(dist, path), { throwIfNoEntry: false })?.isFile()
);
console.log(JSON.stringify({ checked: files.size, missing: missing.sort() }));
if (missing.length) process.exitCode = 1;
