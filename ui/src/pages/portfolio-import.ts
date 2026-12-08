import { t } from "../i18n/messages"
import { createContext, useContext } from "react"

// Opens the one import dialog of the portfolio pages, with files to preview at once or empty;
// PortfolioImportLayout provides it.
export const OpenImport = createContext<(files?: File[]) => void>(() => {})
export const useOpenImport = () => useContext(OpenImport)

// What the portfolio import reads, for its drop targets.
export const IMPORT_ACCEPT = ".pdf,.zip,.csv,application/pdf,application/zip,text/csv"
export const IMPORT_LABEL = t("Consorsbank or ING statements, ZIP archives of them, or a CSV file")

export function importPrompt(isDesktop: boolean): string {
  return isDesktop
    ? t("Drop Consorsbank or ING statements (PDF or ZIP) or a CSV file, or choose them")
    : t("Choose Consorsbank or ING statements (PDF or ZIP) or a CSV file")
}
