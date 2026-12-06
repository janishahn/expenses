import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt, useOpenImport } from "./portfolio-import"

// The drop target of an empty Portfolio page: files dropped or chosen here open the import dialog,
// which previews them at once.
export function PortfolioImportDrop() {
  const isDesktop = useIsDesktop()
  const openImport = useOpenImport()
  return (
    <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} onFiles={openImport}>
      {importPrompt(isDesktop)}
    </FileDrop>
  )
}
