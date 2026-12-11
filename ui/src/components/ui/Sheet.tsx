import { t } from "../../i18n/messages"
import { useId, type CSSProperties, type ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import clsx from "clsx"
import { IconButton } from "./Button"
import { BudgetBar } from "./Charts"
import { Menu } from "./Menu"
import { Term } from "./Term"
import s from "./kit.module.css"

export function Sheet({
  title,
  meta,
  actions,
  menu,
  body = "padded",
  flat = false,
  children,
}: {
  title?: ReactNode
  meta?: ReactNode
  actions?: ReactNode
  menu?: ReactNode
  body?: "padded" | "flush"
  flat?: boolean
  children: ReactNode
}) {
  const titleId = useId()
  return (
    <section className={clsx(s.card, flat && s.cardFlat)} aria-labelledby={title != null ? titleId : undefined}>
      {title != null || actions || menu ? (
        <div className={s.ch}>
          {title != null ? <h2 id={titleId}>{title}</h2> : null}
          {meta != null ? <span className={s.meta}>{meta}</span> : null}
          <span className={s.sp} />
          {actions || menu ? (
            <div className={s.chEnd}>
              {actions}
              {menu ? (
                <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
                  {menu}
                </Menu>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}
      <div className={body === "padded" ? s.cbody : s.cbodyFlush}>{children}</div>
    </section>
  )
}

export function CardForm({ onSubmit, children }: { onSubmit: () => void; children: ReactNode }) {
  return (
    <form
      className={s.cardForm}
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      {children}
    </form>
  )
}

export function FormCard({ top, main, side, wide }: { top?: ReactNode; main: ReactNode; side?: ReactNode; wide?: ReactNode }) {
  return (
    <section className={clsx(s.card, s.formCard)}>
      <div className={s.formCols}>
        {top != null ? <div className={s.formTop}>{top}</div> : null}
        <div className={s.formMain}>{main}</div>
        {side != null ? <div className={s.formSide}>{side}</div> : null}
        {wide != null ? <div className={s.formWide}>{wide}</div> : null}
      </div>
    </section>
  )
}

export function FileRow({ icon: IconComponent, name, meta, action }: { icon: Icon; name: string; meta?: ReactNode; action?: ReactNode }) {
  return (
    <div className={s.fileRow}>
      <IconComponent aria-hidden="true" />
      <span className={s.fileName}>{name}</span>
      {meta != null ? <span className={s.fileMeta}>{meta}</span> : null}
      <span className={s.sp} />
      {action}
    </div>
  )
}

export function CodeBlock({ label, children }: { label: string; children: string }) {
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- A scrollable region takes focus so the keyboard can scroll it.
    <pre className={s.code} aria-label={label} tabIndex={0}>
      {children}
    </pre>
  )
}

export type Metric = {
  label: string
  definition?: string
  value: ReactNode
  detail?: ReactNode
}

function MetricLabel({ metric }: { metric: Metric }) {
  return metric.definition ? <Term label={metric.label} definition={metric.definition} /> : metric.label
}

export function MetricStrip({ metrics }: { metrics: Metric[] }) {
  return (
    <div className={s.stripWrap}>
      <section className={clsx(s.card, s.strip)} style={{ "--n": metrics.length } as CSSProperties}>
        {metrics.map((metric) => (
          <div key={metric.label}>
            <div className={s.lab}>
              <MetricLabel metric={metric} />
            </div>
            <div className={s.num}>{metric.value}</div>
            {metric.detail != null ? <div className={s.delta}>{metric.detail}</div> : null}
          </div>
        ))}
      </section>
    </div>
  )
}

export type SummaryBudget = {
  label: string
  used: ReactNode
  ratio: number
  over: boolean
  pace: number | null
  remaining: ReactNode
  projection?: ReactNode
  projectionOver?: boolean
}

export function SummaryCard({
  lead,
  budget,
  metrics,
  details = false,
}: {
  lead: Metric
  budget?: SummaryBudget
  metrics: Metric[]
  details?: boolean
}) {
  return (
    <section className={clsx(s.card, s.summary)}>
      <div>
        <div className={s.lab}>
          <MetricLabel metric={lead} />
        </div>
        <div className={s.summaryNum}>{lead.value}</div>
        {lead.detail != null ? <div className={s.delta}>{lead.detail}</div> : null}
      </div>
      {budget ? (
        <div role="group" aria-label={budget.label} className={s.summaryBudget}>
          <div className={s.summaryLine}>
            <span className={s.lab}>{budget.label}</span>
            <span className={s.muted}>{budget.used}</span>
          </div>
          <BudgetBar ratio={budget.ratio} over={budget.over} pace={budget.pace} />
          <div className={s.summaryLine}>
            <span className={s.muted}>{budget.remaining}</span>
            {budget.projection != null ? (
              <span className={budget.projectionOver ? s.over : s.muted}>{budget.projection}</span>
            ) : null}
          </div>
        </div>
      ) : null}
      <div className={s.summaryRow}>
        {metrics.map((metric) => (
          <div key={metric.label}>
            <div className={s.lab}>
              <MetricLabel metric={metric} />
            </div>
            <div className={s.summaryValue}>{metric.value}</div>
            {details && metric.detail != null ? <div className={s.delta}>{metric.detail}</div> : null}
          </div>
        ))}
      </div>
    </section>
  )
}
