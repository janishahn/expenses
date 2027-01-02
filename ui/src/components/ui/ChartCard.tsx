import { t } from "../../i18n/messages"
import { useContext, useId, useState, type ReactNode } from "react"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import clsx from "clsx"
import { Button, IconButton } from "./Button"
import { TipOpen } from "./chart-pointer"
import { EmptyState } from "./EmptyState"
import { Menu, MenuItem } from "./Menu"
import s from "./kit.module.css"
import { Link } from "react-router-dom"

export type LegendEntry = {
  key: string
  label: ReactNode
  color: string
  mark?: "box" | "line" | "dash" | "area" | "partial" | "dot" | "ring"
}

export type ChartFocus = { key: string | null; set: (key: string | null) => void }

const markClass = {
  box: undefined,
  line: s.swatchLine,
  dash: s.swatchDash,
  area: s.swatchArea,
  partial: s.partialMark,
  dot: s.swatchDot,
  ring: s.swatchRing,
}

export function Swatch({ color, mark = "box" }: { color: string; mark?: LegendEntry["mark"] }) {
  return (
    <span
      aria-hidden="true"
      className={clsx(s.swatch, markClass[mark])}
      style={mark === "dash" || mark === "ring" ? { color } : mark === "partial" ? undefined : { background: color }}
    />
  )
}

export function ChartCard({
  title,
  meta,
  view,
  controls,
  controlsBelow = false,
  lead,
  menu,
  table,
  legend,
  legendAction,
  empty,
  loading,
  children,
}: {
  title: ReactNode
  meta?: ReactNode
  view?: ReactNode
  controls?: ReactNode
  controlsBelow?: boolean
  lead?: { value?: ReactNode; detail?: ReactNode; note?: ReactNode }
  menu?: ReactNode
  table: ReactNode | (() => ReactNode)
  legend?: LegendEntry[]
  legendAction?: ReactNode
  empty?: ReactNode
  loading?: ReactNode
  children: (focus: ChartFocus) => ReactNode
}) {
  const titleId = useId()
  const [asTable, setAsTable] = useState(false)
  const [focusKey, setFocusKey] = useState<string | null>(null)
  const focus = { key: focusKey, set: setFocusKey }
  return (
    <section className={s.card} aria-labelledby={titleId}>
      <div className={clsx(s.ch, controlsBelow && s.chControlsBelow)}>
        <h2 id={titleId}>{title}</h2>
        {meta != null ? <span className={s.meta}>{meta}</span> : null}
        <span className={s.sp} />
        <div className={s.chEnd}>
          {view != null ? <span className={s.chView}>{view}</span> : null}
          {controls != null ? <span className={s.chControls}>{controls}</span> : null}
          <Menu label={t("Chart options")} trigger={<IconButton icon={DotsThreeIcon} label={t("Chart options")} />}>
            <MenuItem checked={asTable} onSelect={() => setAsTable(!asTable)}>{t("Show as table")}</MenuItem>
            {menu}
          </Menu>
        </div>
      </div>
      {lead ? (
        <div className={s.chartLead}>
          {lead.value != null ? <div className={s.summaryNum}>{lead.value}</div> : null}
          {lead.detail != null ? <div className={s.delta}>{lead.detail}</div> : null}
          {lead.note != null ? <div className={s.delta}>{lead.note}</div> : null}
        </div>
      ) : null}
      <div className={s.cbody}>
        {empty != null ? (
          <>
            <EmptyState inline>{empty}</EmptyState>
            {legendAction != null ? <div className={s.legend}>{legendAction}</div> : null}
          </>
        ) : asTable ? (
          <>
            {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- A scrollable region takes focus so the keyboard can scroll it. */}
            <div className={s.tableScroll} role="group" aria-labelledby={titleId} tabIndex={0}>{loading ?? (typeof table === "function" ? table() : table)}</div>
            {legendAction != null ? <div className={s.legend}>{legendAction}</div> : null}
          </>
        ) : (
          <>
            <div className={s.chartBody}>{loading ?? children(focus)}</div>
            {legend?.length || legendAction != null ? (
              <div className={s.legend}>
                {(legend ?? []).map((entry) => (
                  <span
                    key={entry.key}
                    className={s.legendItem}
                    data-dim={focusKey !== null && focusKey !== entry.key ? "" : undefined}
                    onPointerEnter={() => setFocusKey(entry.key)}
                    onPointerLeave={() => setFocusKey(null)}
                  >
                    <Swatch color={entry.color} mark={entry.mark} />
                    {entry.label}
                  </span>
                ))}
                {legendAction}
              </div>
            ) : null}
          </>
        )}
      </div>
    </section>
  )
}

export function TableLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={s.tableLink}>
      {children}
    </Link>
  )
}

export function ChartTable({
  label,
  columns,
  rows,
}: {
  label: string
  columns: string[]
  rows: Array<{ key: string; cells: ReactNode[] }>
}) {
  return (
    <table className={s.dataTable} aria-label={label}>
      <thead>
        <tr>
          {columns.map((column) => (
            <th key={column} scope="col">
              {column}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.key}>
            {row.cells.map((cell, index) =>
              index === 0 ? (
                <th key={index} scope="row">
                  {cell}
                </th>
              ) : (
                <td key={index}>{cell}</td>
              )
            )}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export function ChartTooltip({
  title,
  period,
  rows,
  actionLabel = t("Transactions"),
}: {
  title?: ReactNode
  period?: ReactNode
  rows: Array<{ key: string; label: ReactNode; value: ReactNode; color?: string; mark?: LegendEntry["mark"] }>
  actionLabel?: string
}) {
  const open = useContext(TipOpen)
  return (
    <div className={clsx(s.floatLayer, s.tip, s.chartTip)}>
      {title != null ? <div className={s.chartTipTitle}>{title}</div> : null}
      {period != null ? <div className={s.chartTipPeriod}>{period}</div> : null}
      {rows.map((row) => (
        <div key={row.key} className={s.chartTipRow}>
          {row.color ? <Swatch color={row.color} mark={row.mark} /> : null}
          <span>{row.label}</span>
          <b>{row.value}</b>
        </div>
      ))}
      {open ? (
        <Button size="small" style={{ pointerEvents: "auto", justifySelf: "start", marginTop: 4 }} onClick={open}>
          {actionLabel}
        </Button>
      ) : null}
    </div>
  )
}
