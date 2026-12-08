import type { ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import clsx from "clsx"
import s from "./kit.module.css"

// One line of text that ends in an action. Inline empty states sit inside cards and sections.
export function EmptyState({
  icon: IconComponent,
  children,
  action,
  inline = false,
}: {
  icon?: Icon
  children: ReactNode
  // One button, or several side by side (a fragment).
  action?: ReactNode
  inline?: boolean
}) {
  return (
    <div className={clsx(s.empty, inline && s.emptyInline)}>
      {IconComponent ? <IconComponent aria-hidden="true" /> : null}
      <div>{children}</div>
      {action != null ? <div className={s.emptyActions}>{action}</div> : null}
    </div>
  )
}

// A state label with its icon: ok uses the income tone, bad uses the problem tone.
export function Status({
  icon: IconComponent,
  tone = "neutral",
  wrap = false,
  lines = [],
  children,
}: {
  icon?: Icon
  // neutral is muted; ink reads as body text, for a line that asks for attention later.
  tone?: "neutral" | "ink" | "ok" | "bad"
  wrap?: boolean
  // Facts about the state, one muted line each under it.
  lines?: ReactNode[]
  children: ReactNode
}) {
  return (
    <span
      className={clsx(
        s.status,
        tone === "ink" && s.statusInk,
        tone === "ok" && s.statusOk,
        tone === "bad" && s.statusBad,
        (wrap || lines.length > 0) && s.statusWrap
      )}
    >
      {IconComponent ? <IconComponent aria-hidden="true" /> : null}
      <span>
        {children}
        {lines.map((line, index) => (
          <span key={index} className={s.statusLine}>
            {line}
          </span>
        ))}
      </span>
    </span>
  )
}
