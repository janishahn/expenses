import { t } from "../../i18n/messages"
import type { ReactNode } from "react"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import s from "./kit.module.css"

export function TagChip({
  children,
  leading,
  onRemove,
}: {
  children: ReactNode
  leading?: ReactNode
  onRemove?: () => void
}) {
  return (
    <span className={s.tag}>
      {leading}
      <span className={s.tagText}>{children}</span>
      {onRemove ? (
        <button type="button" className={s.tagRemove} aria-label={typeof children === "string" ? t("Remove {value}", { value: children }) : t("Remove tag")} onClick={onRemove}>
          <XIcon aria-hidden="true" />
        </button>
      ) : null}
    </span>
  )
}

// Up to `max` chips, then "+N". In a row the chips shorten to fit; `wrap` shows each in full on as many lines as needed.
export function TagChips({ names, max = 2, wrap = false }: { names: string[]; max?: number; wrap?: boolean }) {
  return (
    <span className={clsx(s.tags, wrap && s.tagsWrap)}>
      {names.slice(0, max).map((name) => (
        <span key={name} className={s.tag}>
          <span className={s.tagText}>{name}</span>
        </span>
      ))}
      {names.length > max ? <span className={s.more}>+{names.length - max}</span> : null}
    </span>
  )
}
