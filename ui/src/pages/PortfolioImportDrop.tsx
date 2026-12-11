import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt, useOpenImport } from "./portfolio-import"

export function PortfolioImportDrop() {
  const isDesktop = useIsDesktop()
  const openImport = useOpenImport()
  return (
    <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} onFiles={openImport}>
      {importPrompt(isDesktop)}
    </FileDrop>
  )
}
