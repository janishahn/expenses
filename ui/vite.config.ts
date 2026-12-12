import { defineConfig, type Plugin } from 'vite'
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

export default defineConfig({
  plugins: [react(), iconWeights],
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
        manualChunks(id) {
          if (
            id.includes("/node_modules/react/") ||
            id.includes("/node_modules/react-dom/") ||
            id.includes("/node_modules/react-router-dom/")
          ) {
            return "react"
          }
          if (id.includes("/node_modules/@tanstack/react-query/")) {
            return "query"
          }
          if (
            id.includes("/node_modules/@tiptap/") ||
            id.includes("/node_modules/prosemirror-") ||
            id.includes("/node_modules/tiptap-markdown/") ||
            id.includes("/node_modules/markdown-it/")
          ) {
            return "tiptap"
          }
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
