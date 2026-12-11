import { t } from "../../i18n/messages"
export function categoryColor(slot: number | null | undefined): string {
  return slot == null ? "var(--cat-other)" : `var(--cat-${slot})`
}

export const CATEGORY_PALETTE = [t("Indigo"), t("Green"), t("Orange"), t("Pink"), t("Teal"), t("Ochre"), t("Violet"), t("Brown")] as const

export const ICON_SIZE = { chrome: 16, tab: 20, chip: 12 } as const
