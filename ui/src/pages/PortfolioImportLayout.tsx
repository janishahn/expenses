import { t } from "../i18n/messages"
import { Suspense, lazy, useState } from "react"
import { Outlet, useOutletContext, useSearchParams } from "react-router-dom"
import type { AppShellOutletContext } from "../app/AppShell"
import { usePortfolioRefresh } from "../app/portfolio"
import { PageFileDrop } from "../components/ui/FileDrop"
import { OpenImport } from "./portfolio-import"

const PortfolioImportDialog = lazy(() => import("./PortfolioImportDialog").then((module) => ({ default: module.PortfolioImportDialog })))

export function PortfolioImportLayout() {
  const outletContext = useOutletContext<AppShellOutletContext>()
  const [searchParams] = useSearchParams()
  const [importing, setImporting] = useState<{ files?: File[] } | null>(null)
  usePortfolioRefresh()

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
