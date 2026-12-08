import { t } from "../../i18n/messages"
import clsx from "clsx"
import { formatAmount, formatCurrency, formatPercent, formatSigned, shownValue, type AmountKind } from "../../app/format"
import { usePrivacy } from "../../app/privacy"
import s from "./kit.module.css"

export function Amount({
  cents,
  kind = "balance",
  decimals = true,
  tone,
  currency = "EUR",
  className,
}: {
  cents: number
  kind?: AmountKind
  decimals?: boolean
  // Override the tone, e.g. "over" for an exceeded budget or "muted" for secondary figures.
  tone?: "income" | "over" | "muted" | "faint"
  // Recurring rules may be kept in US dollars and bank rows in their statement's currency;
  // everything else is in euros. Other currencies show their code.
  currency?: string
  className?: string
}) {
  const hidden = usePrivacy()
  const symbol = currency === "EUR" ? "€" : currency === "USD" ? "$" : currency
  const text = formatAmount(cents, kind, decimals, symbol)
  const toneClass =
    tone === "income" || (!tone && kind === "income")
      ? s.in
      : tone === "over"
        ? s.over
        : tone === "muted"
          ? s.muted
          : tone === "faint"
            ? s.faint
            : undefined
  if (hidden) {
    // A fixed placeholder, so neither the digits nor the length of the real amount show.
    return (
      <span className={clsx(s.tab, className)}>
        <span className={s.mask} aria-hidden="true">
          {formatAmount(888_888, "balance", decimals, symbol)}
        </span>
        <span className="sr-only">{t("Hidden amount")}</span>
      </span>
    )
  }
  return <span className={clsx(s.tab, toneClass, className)}>{text}</span>
}

// A range of whole euros with one currency sign: "51 102–57 164 €". A negative upper end gets a
// spaced dash, so the dash and its minus sign stay apart: "−223 125 – −219 845 €".
export function AmountRange({ low, high }: { low: number; high: number }) {
  const hidden = usePrivacy()
  if (hidden) return <Amount cents={0} decimals={false} />
  const from = formatSigned(Math.min(shownValue(low, false), 0), formatCurrency(Math.abs(low), false))
  const dash = shownValue(high, false) < 0 ? " – " : "–"
  return <span className={s.range}>{`${from}${dash}${formatAmount(high, "balance", false)}`}</span>
}

// A gain or loss: the income tone with "+" when positive, "−" when negative.
export function Gain({ cents }: { cents: number }) {
  return <Amount cents={cents} kind="signed" tone={cents > 0 ? "income" : undefined} />
}

// A change in percent to one decimal, toned like a gain: "+0,6 %", "−1,2 %".
export function PercentChange({ percent }: { percent: number }) {
  return <span className={clsx(s.tab, Math.round(percent * 10) > 0 && s.in)}>{formatPercent(percent, { signed: true, tenths: true })}</span>
}
