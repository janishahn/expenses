import { t } from "../../i18n/messages"
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import { XIcon } from "@phosphor-icons/react/X"
import clsx from "clsx"
import s from "./kit.module.css"

type PillProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  icon?: Icon
  leading?: ReactNode
  set?: boolean
  count?: number
  onClear?: () => void
  clearLabel?: string
}

export const Pill = forwardRef<HTMLButtonElement, PillProps>(function Pill(
  { icon: IconComponent, leading, set = false, count, onClear, clearLabel, className, children, type = "button", ...props },
  ref
) {
  const pill = (
    <button ref={ref} type={type} className={clsx(s.pill, set && s.pillSet, className)} {...props}>
      {IconComponent ? <IconComponent aria-hidden="true" /> : leading}
      <span className={s.pillLabel}>{children}</span>
      {count ? (
        <span className={s.pillCount} aria-hidden="true">
          {count}
        </span>
      ) : null}
    </button>
  )
  if (!onClear) return pill
  return (
    <span className={clsx(s.pill, s.pillSet)}>
      <button ref={ref} type={type} className={s.pillInner} {...props}>
        {IconComponent ? <IconComponent aria-hidden="true" /> : leading}
        <span className={s.pillLabel}>{children}</span>
      </button>
      <button type="button" className={s.pillX} aria-label={clearLabel ?? t("Clear")} onClick={onClear}>
        <XIcon aria-hidden="true" />
      </button>
    </span>
  )
})
