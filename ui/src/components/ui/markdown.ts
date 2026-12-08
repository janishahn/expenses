import { t } from "../../i18n/messages"

export const MARKDOWN_FOOTNOTES = {
  footnoteLabel: t("Footnotes"),
  footnoteBackLabel: (referenceIndex: number, rereferenceIndex: number) => t("Back to reference {reference}", {
    reference: rereferenceIndex > 1 ? `${referenceIndex + 1}-${rereferenceIndex}` : referenceIndex + 1,
  }),
}
