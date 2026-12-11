import { t } from "../../i18n/messages"
import type { ReactNode } from "react"
import clsx from "clsx"
import { formatPercent } from "../../app/format"
import s from "./kit.module.css"

function percent(confidence: number): string {
  return formatPercent(confidence * 100)
}

export function SuggestionBox({
  leading,
  name,
  confidence,
  children,
}: {
  leading?: ReactNode
  name: string
  confidence: number
  children: ReactNode
}) {
  return (
    <div className={s.sugg}>
      <div className={s.suggLabel}>{t("Suggestion")}</div>
      <div className={s.suggHead}>
        {leading}
        <b>{name}</b>
        <span className={s.sp} />
        <span className={s.tab}>{t("{value} confidence", { value: percent(confidence) })}</span>
      </div>
      <div className={s.suggActs}>{children}</div>
    </div>
  )
}

export function Confidence({ value }: { value: number | null }) {
  return (
    <span className={clsx(s.cell, s.cellR, s.muted, s.tab)}>
      {value === null ? null : (
        <>
          {percent(value)}
          <span className="sr-only"> {t("confidence")}</span>
        </>
      )}
    </span>
  )
}
