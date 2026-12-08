import { t } from "../../i18n/messages"
import { useEffect, type ReactNode } from "react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import { IconButton } from "./Button"
import { useBottomLayer } from "./layout-state"
import { Menu } from "./Menu"
import s from "./kit.module.css"

// Floating actions for the selected rows. On mobile it replaces the tab bar.
export function BulkBar({
  count,
  active = false,
  onClear,
  selectionMenu,
  children,
}: {
  count: number
  // Mobile selection mode shows the bar before the first row is picked.
  active?: boolean
  onClear: () => void
  // Items behind the count, such as "Select all 214 matching".
  selectionMenu?: ReactNode
  children: ReactNode
}) {
  const shown = active || count > 0
  useBottomLayer(shown)
  // The desktop toast lifts above the bar while it shows.
  useEffect(() => {
    if (!shown) return
    document.documentElement.dataset.bulkOpen = "true"
    return () => {
      delete document.documentElement.dataset.bulkOpen
    }
  }, [shown])
  if (!shown) return null
  return (
    <div role="toolbar" aria-label={t("Selected rows")} className={clsx(s.floatLayer, s.bulk)}>
      {selectionMenu ? (
        <Menu
          label={t("Selection")}
          align="start"
          trigger={
            <button type="button" className={clsx(s.btn, s.btnGhost, s.bulkN)}>
              <span>
                <span className={s.bulkCount}>{count}</span> {t("selected")}</span>
              <CaretDownIcon aria-hidden="true" />
            </button>
          }
        >
          {selectionMenu}
        </Menu>
      ) : (
        <span className={s.bulkN}>
          <span className={s.bulkCount}>{count}</span> {t("selected")}</span>
      )}
      {children}
      <IconButton icon={XIcon} label={t("Clear selection")} onClick={onClear} />
    </div>
  )
}
