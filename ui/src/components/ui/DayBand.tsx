import type { ReactNode } from "react"
import clsx from "clsx"
import s from "./kit.module.css"

export function DayBand({
  label,
  count,
  end,
  ledger = false,
  anchor,
}: {
  label: ReactNode
  count?: number
  end?: ReactNode
  ledger?: boolean
  anchor?: string
}) {
  return (
    <div id={anchor} className={clsx(s.day, ledger && s.dayLedger)}>
      <span>
        {label}
        {count != null ? <span className={s.dayCount}> {count}</span> : null}
      </span>
      {end != null ? <span className={s.dayEnd}>{end}</span> : null}
    </div>
  )
}
