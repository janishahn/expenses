import { t } from "../../i18n/messages"
// A category's color is its stored palette slot (1–8); no category, or the folded rest of a
// chart, is Other.
export function categoryColor(slot: number | null | undefined): string {
  return slot == null ? "var(--cat-other)" : `var(--cat-${slot})`
}

// The palette's names, slot 1 first, for the swatches that choose a category's color.
export const CATEGORY_PALETTE = [t("Indigo"), t("Green"), t("Orange"), t("Pink"), t("Teal"), t("Ochre"), t("Violet"), t("Brown")] as const

// The three icon sizes (DESIGN.md): chrome, the mobile tab bar, and the ✕ inside pills and chips.
export const ICON_SIZE = { chrome: 16, tab: 20, chip: 12 } as const
