import type { ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import clsx from "clsx"
import s from "./kit.module.css"

export function EmptyState({
  icon: IconComponent,
  children,
  action,
  inline = false,
}: {
  icon?: Icon
  children: ReactNode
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

export function Waiting({ active, children }: { active: boolean; children: ReactNode }) {
  return <div aria-busy={active || undefined} className={s.waiting}>{children}</div>
}

export function Status({
  icon: IconComponent,
  tone = "neutral",
  wrap = false,
  lines = [],
  children,
}: {
  icon?: Icon
  tone?: "neutral" | "ink" | "ok" | "bad"
  wrap?: boolean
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
