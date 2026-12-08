import { t } from "../i18n/messages"
import { Suspense, lazy, useEffect, useState } from "react"
import { Outlet, useOutletContext, useSearchParams } from "react-router-dom"
import type { AppShellOutletContext } from "../app/AppShell"
import { PageDropCue } from "../components/ui/FileDrop"
import { OpenImport } from "./portfolio-import"

// Loaded on the first import, so the pages don't wait for it.
const PortfolioImportDialog = lazy(() => import("./PortfolioImportDialog").then((module) => ({ default: module.PortfolioImportDialog })))

// A file drag carries "Files"; text or links dragged within the page don't.
const carriesFiles = (event: DragEvent) => Boolean(event.dataTransfer?.types.includes("Files"))
// An open dialog takes files only on its own drop target.
const dialogOpen = () => document.querySelector('[role="dialog"]') !== null

// The portfolio pages' import: files dropped anywhere on them (outside a dialog and its own drop
// targets) open the import dialog, which falls back to the depot the page is filtered to.
export function PortfolioImportLayout() {
  const outletContext = useOutletContext<AppShellOutletContext>()
  const [searchParams] = useSearchParams()
  const [importing, setImporting] = useState<{ files?: File[] } | null>(null)
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    // dragenter and dragleave fire for every element crossed; the depth tells when the page is left.
    let depth = 0
    const enter = (event: DragEvent) => {
      if (!carriesFiles(event) || dialogOpen()) return
      depth += 1
      setDragging(true)
    }
    const leave = (event: DragEvent) => {
      if (!carriesFiles(event)) return
      depth = Math.max(0, depth - 1)
      if (!depth) setDragging(false)
    }
    // Files dropped anywhere else never make the browser open them in place of the app.
    const over = (event: DragEvent) => {
      if (carriesFiles(event)) event.preventDefault()
    }
    const drop = (event: DragEvent) => {
      depth = 0
      setDragging(false)
      if (!carriesFiles(event)) return
      // A drop target, such as the empty page's or the dialog's, took the files already.
      const taken = event.defaultPrevented
      event.preventDefault()
      if (taken || dialogOpen()) return
      const files = [...(event.dataTransfer?.files ?? [])]
      if (files.length) setImporting({ files })
    }
    window.addEventListener("dragenter", enter)
    window.addEventListener("dragleave", leave)
    window.addEventListener("dragover", over)
    window.addEventListener("drop", drop)
    return () => {
      window.removeEventListener("dragenter", enter)
      window.removeEventListener("dragleave", leave)
      window.removeEventListener("dragover", over)
      window.removeEventListener("drop", drop)
    }
  }, [])

  return (
    <OpenImport.Provider value={(files) => setImporting({ files })}>
      <Outlet context={outletContext} />
      {dragging ? <PageDropCue>{t("Drop to import")}</PageDropCue> : null}
      {importing ? (
        <Suspense fallback={null}>
          <PortfolioImportDialog
            preferredDepot={Number(searchParams.get("depot")) || null}
            files={importing.files}
            onClose={() => setImporting(null)}
          />
        </Suspense>
      ) : null}
    </OpenImport.Provider>
  )
}
