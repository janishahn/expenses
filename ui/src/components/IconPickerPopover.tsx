import { t } from "../i18n/messages"
import { lazy, Suspense, type ReactElement } from "react"
import { EmptyState } from "./ui/EmptyState"
import { Popover } from "./ui/Popover"

const IconPicker = lazy(() => import("./IconPicker"))

export function IconPickerPopover({
  value,
  onChange,
  trigger,
}: {
  value: string | null
  onChange: (iconKey: string) => void
  trigger: ReactElement
}) {
  return (
    <Popover form label={t("Icon")} trigger={trigger}>
      {(close) => (
        <Suspense fallback={<EmptyState inline>{t("Loading icons…")}</EmptyState>}>
          <IconPicker
            value={value}
            onPick={(iconKey) => {
              onChange(iconKey)
              close()
            }}
          />
        </Suspense>
      )}
    </Popover>
  )
}
