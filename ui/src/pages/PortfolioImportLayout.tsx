import { t } from "../i18n/messages"
import { Suspense, lazy, useState } from "react"
import { Outlet, useOutletContext, useSearchParams } from "react-router-dom"
import type { AppShellOutletContext } from "../app/AppShell"
import { PageFileDrop } from "../components/ui/FileDrop"
import { OpenImport } from "./portfolio-import"

// Loaded on the first import, so the pages don't wait for it.
const PortfolioImportDialog = lazy(() => import("./PortfolioImportDialog").then((module) => ({ default: module.PortfolioImportDialog })))

// The portfolio pages' import: files dropped anywhere on them (outside a dialog and its own drop
// targets) open the import dialog, which falls back to the depot the page is filtered to.
export function PortfolioImportLayout() {
  const outletContext = useOutletContext<AppShellOutletContext>()
  const [searchParams] = useSearchParams()
  const [importing, setImporting] = useState<{ files?: File[] } | null>(null)

  return (
    <OpenImport.Provider value={(files) => setImporting({ files })}>
      <Outlet context={outletContext} />
      <PageFileDrop onFiles={(files) => setImporting({ files })}>{t("Drop to import")}</PageFileDrop>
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
