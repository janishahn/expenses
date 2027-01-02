import { defineConfig, type Plugin, type Rollup } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'node:path'

const apiProxyTarget = process.env.VITE_API_PROXY_TARGET ?? "http://localhost:8000"

const iconWeights: Plugin = {
  name: "expenses-icon-weights",
  apply: "build",
  transform(code, id) {
    if (!id.includes("/@phosphor-icons/react/dist/defs/")) return
    for (const statement of this.parse(code).body) {
      if (statement.type !== "VariableDeclaration") continue
      const map = statement.declarations[0].init
      if (map?.type !== "NewExpression" || map.callee.type !== "Identifier" || map.callee.name !== "Map") continue
      const weights = map.arguments[0]
      if (weights?.type !== "ArrayExpression") return
      const kept: string[] = []
      for (const entry of weights.elements) {
        if (entry?.type !== "ArrayExpression") return
        const key = entry.elements[0]
        if (key?.type !== "Literal") return
        if (key.value === "regular" || key.value === "bold" || key.value === "fill") {
          const { start, end } = entry as typeof entry & { start: number; end: number }
          kept.push(code.slice(start, end))
        }
      }
      const { start, end } = weights as typeof weights & { start: number; end: number }
      return code.slice(0, start) + "[" + kept.join(",") + "]" + code.slice(end)
    }
  },
}

const packages = (...names: string[]) => new RegExp(`/node_modules/(${names.join("|")})/`)

const LIBRARY_CHUNKS: Array<[string, RegExp]> = [
  ["react", /commonjsHelpers/],
  ["react", packages("react", "react-dom", "react-router", "react-router-dom", "scheduler", "cookie", "set-cookie-parser")],
  ["query", packages("@tanstack")],
  [
    "tiptap",
    packages(
      "@tiptap", "prosemirror-[^/]+", "tiptap-markdown", "markdown-it", "markdown-it-task-lists", "entities", "fast-equals", "linkify-it",
      "linkifyjs", "mdurl", "orderedmap", "punycode.js", "rope-sequence", "uc.micro", "use-sync-external-store", "w3c-keyname"
    ),
  ],
]

const SHARED_CHUNK = "shared"
const SHARED_CHUNK_MIN_PAGES = 5

const rootsByModule = new Map<string, Set<string>>()

function isSharedByPages(id: string, { getModuleInfo }: Rollup.ManualChunkMeta): boolean {
  if (!rootsByModule.size) {
    const visit = (module: string, root: string) => {
      const roots = rootsByModule.get(module) ?? new Set<string>()
      if (roots.has(root)) return
      rootsByModule.set(module, roots.add(root))
      for (const imported of getModuleInfo(module)?.importedIds ?? []) visit(imported, root)
    }
    const main = path.resolve(__dirname, "src/main.tsx")
    visit(main, main)
    const pages = getModuleInfo(path.resolve(__dirname, "src/app/route-preload.ts"))
    for (const page of pages?.dynamicallyImportedIds ?? []) visit(page, page)
    for (const [module, roots] of rootsByModule) {
      if (roots.has(main)) rootsByModule.delete(module)
    }
  }
  return (rootsByModule.get(id)?.size ?? 0) >= SHARED_CHUNK_MIN_PAGES
}

const preloadSharedChunk: Plugin = {
  name: "expenses-preload-shared-chunk",
  apply: "build",
  transformIndexHtml(_html, { bundle }) {
    return Object.values(bundle ?? {})
      .filter((file) => file.type === "chunk" && file.name === SHARED_CHUNK)
      .map((file) => ({ tag: "link", attrs: { rel: "modulepreload", crossorigin: true, href: `/${file.fileName}` }, injectTo: "head" as const }))
  },
}

export default defineConfig({
  plugins: [react(), iconWeights, preloadSharedChunk],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    manifest: true,
    rollupOptions: {
      onwarn(warning, warn) {
        if (
          warning.message.includes("dynamically imported by") &&
          warning.message.includes("but also statically imported by") &&
          warning.message.includes("/src/components/phosphorUtils.ts")
        ) {
          return
        }
        warn(warning)
      },
      output: {
        onlyExplicitManualChunks: true,
        manualChunks(id, meta) {
          const library = LIBRARY_CHUNKS.find(([, modules]) => modules.test(id))
          if (library) return library[0]
          if (isSharedByPages(id, meta)) return SHARED_CHUNK
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": apiProxyTarget,
    },
  },
})
