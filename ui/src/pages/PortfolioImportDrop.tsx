import { useState } from "react"
import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { PortfolioImportDialog } from "./PortfolioImportDialog"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt } from "./portfolio-import"

// The drop target of an empty Portfolio page: files dropped or chosen here open the import dialog,
// which previews them at once.
export function PortfolioImportDrop() {
  const isDesktop = useIsDesktop()
  const [files, setFiles] = useState<File[] | null>(null)
  return (
    <>
      <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} onFiles={setFiles}>
        {importPrompt(isDesktop)}
      </FileDrop>
      {files ? <PortfolioImportDialog files={files} onClose={() => setFiles(null)} /> : null}
    </>
  )
}
