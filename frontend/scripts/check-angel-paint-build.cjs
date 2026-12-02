const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { gzipSync } = require("node:zlib");
const { assertNoFabricSvgSerialization } = require("./fabric-svg-guard.cjs");

const frontendRoot = path.resolve(__dirname, "..");
const distRoot = path.join(frontendRoot, "dist");
const moduleIndex = path.join(distRoot, "angel-paint", "app", "index.html");
const drawingRoot = path.join(distRoot, "angel-paint", "drawings");
const editorSourceRoot = path.join(frontendRoot, "modules", "angel-paint", "src");
const nginxConfig = path.resolve(frontendRoot, "..", "deploy", "nginx.conf");
const drawingCatalog = path.join(
  frontendRoot,
  "modules",
  "angel-paint",
  "src",
  "drawings.ts",
);

assert.ok(fs.existsSync(moduleIndex), "Angel Paint module index must be copied to dist");
const pendingSourceFiles = [editorSourceRoot];
while (pendingSourceFiles.length > 0) {
  const currentPath = pendingSourceFiles.pop();
  for (const entry of fs.readdirSync(currentPath, { withFileTypes: true })) {
    const entryPath = path.join(currentPath, entry.name);
    if (entry.isDirectory()) {
      pendingSourceFiles.push(entryPath);
    } else if (/\.(?:[cm]?js|jsx|[cm]?ts|tsx)$/i.test(entry.name)) {
      const source = fs.readFileSync(entryPath, "utf8");
      assertNoFabricSvgSerialization(source, path.relative(frontendRoot, entryPath));
    }
  }
}

const nginxSource = fs.readFileSync(nginxConfig, "utf8");
assert.match(nginxSource, /^\s*gzip\s+on\s*;/m, "Frontend Nginx must enable gzip");
const gzipTypes = nginxSource.match(/^\s*gzip_types\b([\s\S]*?);/m)?.[1] ?? "";
assert.match(
  gzipTypes,
  /\btext\/css\b/,
  "Frontend Nginx must compress CSS assets",
);
assert.match(
  gzipTypes,
  /\bapplication\/wasm\b/,
  "Frontend Nginx must compress the optional WebAssembly runtime",
);
const immutableAssetLocation =
  nginxSource.match(/location\s+~\*\s+"[^"]+"\s*\{[^}]+\}/)?.[0] ?? "";
assert.match(
  immutableAssetLocation,
  /\(\?:js\|css\|wasm\)/,
  "The immutable Nginx asset location must include WebAssembly files",
);
assert.match(
  immutableAssetLocation,
  /Cache-Control\s+"public,\s*max-age=31536000,\s*immutable"/,
  "Content-hashed assets must use the one-year immutable cache policy",
);

const html = fs.readFileSync(moduleIndex, "utf8");
const assetReferences = [...html.matchAll(/(?:src|href)=["']([^"']+)["']/g)]
  .map((match) => match[1])
  .filter((reference) => !/^(?:https?:|data:|#)/i.test(reference));

assert.ok(assetReferences.length > 0, "Angel Paint index must reference built assets");
for (const reference of assetReferences) {
  const assetPath = reference.split(/[?#]/, 1)[0];
  const relativePath = assetPath.startsWith("/")
    ? assetPath.slice(1)
    : path.posix.join("angel-paint/app", assetPath);
  assert.ok(
    fs.existsSync(path.join(distRoot, relativePath)),
    `Angel Paint referenced asset must exist in dist: ${reference}`,
  );
}

const moduleDirectory = path.dirname(moduleIndex);
const assetDirectory = path.join(moduleDirectory, "assets");
const wasmAssets = fs
  .readdirSync(assetDirectory)
  .filter((filename) => /\.wasm$/i.test(filename));
assert.ok(wasmAssets.length > 0, "Angel Paint must include its optional WebAssembly runtime");
const MAX_WASM_RUNTIME_BYTES = 30_000_000;
let wasmRuntimeBytes = 0;
for (const filename of wasmAssets) {
  assert.match(
    filename,
    /^.+-[A-Za-z0-9_-]{8,}\.wasm$/i,
    `WebAssembly runtime must have a content-hashed filename for immutable caching: ${filename}`,
  );
  wasmRuntimeBytes += fs.statSync(path.join(assetDirectory, filename)).size;
}
assert.ok(
  wasmRuntimeBytes <= MAX_WASM_RUNTIME_BYTES,
  `Angel Paint optional WASM runtime must stay below ${MAX_WASM_RUNTIME_BYTES} bytes; found ${wasmRuntimeBytes}`,
);
const lucideChunks = fs
  .readdirSync(assetDirectory)
  .filter((filename) => /^lucide-react-.+\.js$/i.test(filename));
assert.equal(
  lucideChunks.length,
  1,
  "The full Lucide icon registry must stay in one deferred chunk",
);
const moduleJavaScriptChunks = fs
  .readdirSync(assetDirectory)
  .filter((filename) => /\.m?js$/i.test(filename));
const MAX_MODULE_JAVASCRIPT_CHUNKS = 30;
assert.ok(
  moduleJavaScriptChunks.length <= MAX_MODULE_JAVASCRIPT_CHUNKS,
  `Angel Paint must stay below ${MAX_MODULE_JAVASCRIPT_CHUNKS} JavaScript chunks; found ${moduleJavaScriptChunks.length}`,
);

const resolveBuiltModule = (reference, importerDirectory = distRoot) => {
  if (reference.startsWith("/")) {
    return path.join(distRoot, reference.slice(1));
  }
  if (reference.startsWith(".")) {
    return path.resolve(importerDirectory, reference);
  }
  return null;
};
const collectStaticModuleGraph = (pageHtml, pageName) => {
  const references = [
    ...pageHtml.matchAll(/<script\b[^>]*type=["']module["'][^>]*src=["']([^"']+)["'][^>]*>/g),
    ...pageHtml.matchAll(/<link\b[^>]*rel=["']modulepreload["'][^>]*href=["']([^"']+)["'][^>]*>/g),
  ].map((match) => match[1]);
  assert.ok(references.length > 0, `${pageName} must define its initial module graph`);

  const loadedModules = new Set();
  const pendingModules = references
    .map((reference) => resolveBuiltModule(reference))
    .filter(Boolean);
  while (pendingModules.length > 0) {
    const filename = pendingModules.pop();
    if (loadedModules.has(filename)) {
      continue;
    }
    assert.ok(fs.existsSync(filename), `${pageName} module must exist: ${filename}`);
    loadedModules.add(filename);
    if (!/\.m?js$/i.test(filename)) {
      continue;
    }
    const source = fs.readFileSync(filename, "utf8");
    const imports = [
      ...source.matchAll(/\bfrom\s*["']([^"']+)["']/g),
      ...source.matchAll(/\bimport\s*["']([^"']+)["']/g),
    ]
      .map((match) => match[1])
      .filter((reference) => reference.startsWith("."));
    pendingModules.push(
      ...imports.map((reference) =>
        resolveBuiltModule(reference, path.dirname(filename)),
      ),
    );
  }
  return loadedModules;
};

const staticallyLoadedModules = collectStaticModuleGraph(html, "Angel Paint");
assert.ok(
  [...staticallyLoadedModules].every(
    (filename) => !/^lucide-react-.+\.js$/i.test(path.basename(filename)),
  ),
  "The full Lucide icon registry must not be in the initial module preload graph",
);
const MAX_INITIAL_JS_GZIP_BYTES = 100_000;
const initialJavaScriptFiles = [...staticallyLoadedModules].filter((filename) =>
  /\.m?js$/i.test(filename),
);
const initialJavaScriptGzipBytes = initialJavaScriptFiles.reduce(
  (total, filename) => total + gzipSync(fs.readFileSync(filename)).length,
  0,
);
assert.ok(
  initialJavaScriptGzipBytes <= MAX_INITIAL_JS_GZIP_BYTES,
  `Angel Paint initial JavaScript must stay below ${MAX_INITIAL_JS_GZIP_BYTES} gzip bytes; found ${initialJavaScriptGzipBytes}`,
);

const rootHtml = fs.readFileSync(path.join(distRoot, "index.html"), "utf8");
const rootModules = collectStaticModuleGraph(rootHtml, "Entropy frontend");
const rootJavaScriptFiles = [...rootModules].filter((filename) =>
  /\.m?js$/i.test(filename),
);
const rootJavaScriptGzipBytes = rootJavaScriptFiles.reduce(
  (total, filename) => total + gzipSync(fs.readFileSync(filename)).length,
  0,
);
const MAX_ROOT_INITIAL_JS_GZIP_BYTES = 120_000;
assert.ok(
  rootJavaScriptGzipBytes <= MAX_ROOT_INITIAL_JS_GZIP_BYTES,
  `Entropy initial JavaScript must stay below ${MAX_ROOT_INITIAL_JS_GZIP_BYTES} gzip bytes; found ${rootJavaScriptGzipBytes}`,
);

const catalogSource = fs.readFileSync(drawingCatalog, "utf8");
const templates = [
  ...catalogSource.matchAll(
    /id:\s*'([^']+)'[^{}]*color:\s*'([^']+)'[^{}]*outline:\s*'([^']+)'/g,
  ),
];
assert.ok(templates.length > 0, "Angel Paint must define at least one drawing template");

const pngSignature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
let verifiedDrawings = 0;
for (const [, templateId, ...images] of templates) {
  for (const filename of images) {
    assert.equal(path.basename(filename), filename, `${templateId} image must be a local filename`);
    const imagePath = path.join(drawingRoot, filename);
    assert.ok(fs.existsSync(imagePath), `Built drawing asset must exist: ${filename}`);
    const signature = fs.readFileSync(imagePath).subarray(0, pngSignature.length);
    assert.deepEqual(signature, pngSignature, `${filename} must be a PNG file`);
    verifiedDrawings += 1;
  }
}

console.log(
  `PASS: Angel Paint index, ${assetReferences.length} referenced bundles, ${verifiedDrawings} catalog PNGs, ${wasmAssets.length} optional WASM runtime(s) (${Math.round(wasmRuntimeBytes / 1_000_000)} MB raw), ${moduleJavaScriptChunks.length} JavaScript chunks, deferred Lucide loading, ${Math.round(initialJavaScriptGzipBytes / 1000)} KB Angel Paint initial JS, and ${Math.round(rootJavaScriptGzipBytes / 1000)} KB Entropy initial JS are valid in dist.`,
);
