import { formatLocale, t } from "../../i18n/messages"
import { categoryLabel } from "../../app/categories"
import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import type { TransactionsResponse, TransactionsSummary } from "../../app/api-types"
import { formatAmountPrivate, formatCount, formatDateRange } from "../../app/format"
import { currentLocalDateTime, dayLabel, dayNet, groupByDay, occurredLabel, rowTitle } from "../../app/transactions"
import { categoryColor } from "./tokens"
import s from "./kit.module.css"

const CONDITIONS = new Intl.ListFormat(formatLocale("en-GB"))

// The Transactions ledger on paper: every row of `list`, then the server's totals for the
// same period and filters. It shows only in print, opens the print dialog when it mounts,
// and calls onDone when the dialog closes.
export function PrintLedger({
  list,
  summary,
  onDone,
}: {
  list: TransactionsResponse
  summary: TransactionsSummary
  onDone: () => void
}) {
  const [printedAt] = useState(() => occurredLabel(currentLocalDateTime()))
  const period = list.period.slug === "all" ? t("All time") : formatDateRange(list.period.start, list.period.end)

  useEffect(() => {
    const pageTitle = document.title
    // Browsers print the title in the page header and name a saved PDF after it.
    // oxlint-disable-next-line design/no-dot-separator -- a browser title, not a label in the app
    document.title = t("Transactions · {period}", { period })
    window.addEventListener("afterprint", onDone)
    // A timer, so Strict Mode's second mount in development opens one dialog.
    const timer = window.setTimeout(() => window.print())
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener("afterprint", onDone)
      document.title = pageTitle
    }
  }, [period, onDone])

  const { filters } = list
  const tagNames = (ids: number[]) => ids.map((id) => list.tags.find((tag) => tag.id === id)?.name ?? t("1 tag")).join(", ")
  // One sentence: "Expenses in Food & Groceries tagged Essential and matching “rewe”".
  const category = categoryLabel(list.categories.find((category) => category.id === filters.category_id)?.name)
  const conditions = [
    filters.included_tag_ids.length ? t("tagged {tags}", { tags: tagNames(filters.included_tag_ids) }) : null,
    filters.excluded_tag_ids.length ? t("not tagged {value}", { value: tagNames(filters.excluded_tag_ids) }) : null,
    filters.query ? t("matching “{query}”", { query: filters.query }) : null,
  ].filter((condition) => condition !== null)
  const subject = filters.type === "expense" ? t("Expenses") : filters.type === "income" ? t("Income") : t("Transactions")
  const scope =
    filters.type || category || conditions.length
      ? [subject, category ? t("in {category}", { category }) : null, CONDITIONS.format(conditions)].filter(Boolean).join(" ")
      : null

  return createPortal(
    <div className={s.print}>
      <div className={s.printMast}>
        <strong>Expenses</strong>
        <span>{t("Printed {printedAt}", { printedAt })}</span>
      </div>
      <h1>{t("Transactions")}</h1>
      <p className={s.printPeriod}>{period}</p>
      {scope ? <p className={s.printScope}>{scope}</p> : null}
      <table className={s.printTable}>
        <thead>
          <tr>
            <th>{t("Description")}</th>
            <th>{t("Category")}</th>
            <th>{t("Amount")}</th>
          </tr>
        </thead>
        {groupByDay(list.items).map((day, index) => (
          <tbody key={`${day.date}-${index}`}>
            <tr className={s.printDay}>
              <td colSpan={2}>{dayLabel(day.date)}</td>
              <td>{day.rows.length > 1 ? formatAmountPrivate(dayNet(day.rows), "signed") : null}</td>
            </tr>
            {day.rows.map((row) => (
              <tr key={row.id}>
                <td>
                  {rowTitle(row)}
                  {row.tags.length ? (
                    <span className={s.printTags}>{row.tags.map((tag) => `#${tag.name}`).join(" ")}</span>
                  ) : null}
                </td>
                <td>
                  <i className={s.printDot} style={{ background: categoryColor(row.category?.color) }} />
                  {categoryLabel(row.category?.name) ?? t("Uncategorized")}
                </td>
                <td>
                  {row.type === "expense" ? (
                    <>
                      {row.reimbursed_total_cents > 0 ? (
                        <s className={s.printCharged}>{formatAmountPrivate(row.amount_cents, "expense")}</s>
                      ) : null}
                      {formatAmountPrivate(row.net_amount_cents, "expense")}
                    </>
                  ) : (
                    <span className={row.is_reimbursement ? s.printMuted : undefined}>
                      {formatAmountPrivate(row.amount_cents, "income")}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        ))}
      </table>
      <dl className={s.printTotals}>
        <div>
          <dt>{t("Spent")}</dt>
          <dd>{formatAmountPrivate(summary.expense_cents)}</dd>
        </div>
        <div>
          <dt>{t("Income")}</dt>
          <dd>{formatAmountPrivate(summary.income_cents)}</dd>
        </div>
        <div className={s.printNetTotal}>
          <dt>{t("Net")}</dt>
          <dd>{formatAmountPrivate(summary.net_cents, "signed")}</dd>
        </div>
      </dl>
      <p className={s.printCount}>
        {summary.count === 1 ? t("1 transaction") : t("{count} transactions", { count: formatCount(summary.count) })}
      </p>
    </div>,
    document.body
  )
}
