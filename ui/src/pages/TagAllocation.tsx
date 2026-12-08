import { t } from "../i18n/messages"
import { Fragment, useState } from "react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioHoldings, PortfolioTagAllocation, PortfolioTagTargets } from "../app/api-types"
import { formatPercent, formatPoints } from "../app/format"
import { PORTFOLIO_KEY, decimalUnitsInput, holdingPath, instrumentName, invalidatePortfolio, parseScaled, useOpenHolding } from "../app/portfolio"
import { useAllInstrumentSettings, useTagTargets } from "../app/portfolio-reports"
import { term } from "../app/terms"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { Dialog } from "../components/ui/Dialog"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Sheet } from "../components/ui/Sheet"
import { Term } from "../components/ui/Term"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"

// Phones drop the value and the target: the deviation says how far the share is from it. Each row
// starts with the disclosure of its holdings.
const COLUMNS: Columns = {
  columns: "28px minmax(0, 1fr) 130px 64px 64px 80px",
  mobileColumns: "28px minmax(0, 1fr) 56px 72px",
}
const INVEST_COLUMNS: Columns = {
  columns: "28px minmax(0, 1fr) 130px 64px 64px 80px 130px",
  mobileColumns: "28px minmax(0, 1fr) 56px 72px auto",
}
// A tag's holding keeps its value on phones too, under the share and deviation.
const MEMBER_COLUMNS: Columns = {
  columns: "28px 18px minmax(0, 1fr) 130px 64px 64px 80px",
  mobileColumns: "28px 18px minmax(0, 1fr) auto",
}
const INVEST_MEMBER_COLUMNS: Columns = { ...MEMBER_COLUMNS, columns: "28px 18px minmax(0, 1fr) 130px 64px 64px 80px 130px" }

function TargetsDialog({ tags, targets, onClose }: { tags: string[]; targets: PortfolioTagTargets["targets"]; onClose: () => void }) {
  const queryClient = useQueryClient()
  // Edited fields; the others show the saved target.
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const draftOf = (tag: string) =>
    Object.hasOwn(drafts, tag) ? drafts[tag] : decimalUnitsInput(targets.find((target) => target.tag === tag)?.target_bp ?? 0, 2)
  const parsed = tags.map((tag) => ({ tag, bp: draftOf(tag).trim() ? parseScaled(draftOf(tag), 2) : 0 }))
  const invalid = parsed.filter((entry) => entry.bp === null || entry.bp > 10_000).map((entry) => entry.tag)
  const total = parsed.reduce((sum, entry) => sum + (entry.bp ?? 0), 0)
  const save = useMutation({
    mutationFn: () =>
      apiFetch<PortfolioTagTargets>("/api/portfolio/tag-targets", {
        method: "PUT",
        body: JSON.stringify({ targets: parsed.filter((entry) => entry.bp).map((entry) => ({ tag: entry.tag, target_bp: entry.bp })) }),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => (open ? null : onClose())}
      title={t("Targets")}
      size="narrow"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" disabled={save.isPending || invalid.length > 0 || total > 10_000} onClick={() => save.mutate()}>{t("Save targets")}</Button>
        </>
      }
    >
      <FieldGrid narrow>
        {tags.map((tag) => (
          <Field key={tag} label={tag} error={invalid.includes(tag) ? t("Enter a share from 0 to 100") : null}>
            <TextField
              short
              inputMode="decimal"
              suffix="%"
              value={draftOf(tag)}
              onChange={(event) => setDrafts((current) => ({ ...current, [tag]: event.target.value }))}
            />
          </Field>
        ))}
        <Field label={t("Total")}>
          <span>{formatPercent(total / 100)}</span>
        </Field>
      </FieldGrid>
      {total > 10_000 ? <FieldError>{t("Targets add up to more than 100 %")}</FieldError> : null}
      {save.isError ? <FieldError>{getApiErrorMessage(save.error, t("Unable to save the targets."))}</FieldError> : null}
    </Dialog>
  )
}

// The real depots' value by the user's tags, each against its target, and where an amount to
// invest would go: to the largest shortfalls first. A tag opens to its holdings, valued from
// `holdings`, the real depots' holdings.
export function TagAllocation({ holdings }: { holdings: PortfolioHoldings }) {
  const openHolding = useOpenHolding()
  const [investInput, setInvestInput] = useState("")
  const [editing, setEditing] = useState(false)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const invest = parseScaled(investInput, 2) ?? 0
  const allocation = useQuery({
    queryKey: [...PORTFOLIO_KEY, "tag-allocation", invest],
    queryFn: () => apiFetch<PortfolioTagAllocation>(`/api/portfolio/allocation/tags?invest_cents=${invest}`),
    placeholderData: (previous) => previous,
  })
  const targets = useTagTargets()
  const settings = useAllInstrumentSettings()
  const data = allocation.data
  const tags = [...new Set([...(settings.data?.settings ?? []).map((entry) => entry.tag), ...(targets.data?.targets ?? []).map((entry) => entry.tag)])]
    .filter((tag): tag is string => Boolean(tag))
    .sort((a, b) => a.localeCompare(b))
  if (!data || !tags.length) return null
  const investing = invest > 0 && data.invest_cents === invest
  const columns = investing ? INVEST_COLUMNS : COLUMNS
  // The share of all depots' value, in percent.
  const shareOf = (row: (typeof data.rows)[number]) => (data.value_cents ? (row.value_cents / data.value_cents) * 100 : null)
  const valueOf = new Map(holdings.holdings.map((holding) => [holding.instrument.id, holding.value_cents]))
  const memberColumns = investing ? INVEST_MEMBER_COLUMNS : MEMBER_COLUMNS
  const toggle = (key: string) =>
    setExpanded((current) => {
      const next = new Set(current)
      if (!next.delete(key)) next.add(key)
      return next
    })
  return (
    <Sheet
      title={t("Tags")}
      actions={
        <>
          <Term {...term("Invest")} />
          <TextField
            short
            inputMode="decimal"
            suffix="€"
            placeholder="500"
            aria-label={t("Amount to invest")}
            value={investInput}
            invalid={investInput.trim() !== "" && parseScaled(investInput, 2) === null}
            onChange={(event) => setInvestInput(event.target.value)}
          />
          <Button variant="ghost" size="small" disabled={!targets.data} onClick={() => setEditing(true)}>{t("Targets")}</Button>
        </>
      }
      body="flush"
    >
      <ListHead {...columns}>
        <span />
        <span>{t("Tag")}</span>
        <Cell align="right" hide="mobile">{t("Value")}</Cell>
        <Cell align="right">{t("Share")}</Cell>
        <Cell align="right" hide="mobile">{t("Target")}</Cell>
        <Cell align="right">{t("Deviation")}</Cell>
        {investing ? <Cell align="right">{t("Next")}</Cell> : null}
      </ListHead>
      <List flat label={t("Value by tag")}>
        {data.rows.map((row) => {
          // Named tags never take the key of No tag.
          const key = row.tag === null ? "none" : `tag:${row.tag}`
          const open = expanded.has(key)
          const members = [...row.instruments].sort((a, b) => (valueOf.get(b.id) ?? 0) - (valueOf.get(a.id) ?? 0))
          return (
            <Fragment key={key}>
              <Row {...columns} label={row.tag ?? t("No tag")}>
                {members.length ? (
                  <IconButton
                    icon={open ? CaretDownIcon : CaretRightIcon}
                    label={open ? t("Hide holdings of {tag}", { tag: row.tag ?? t("No tag") }) : t("Show holdings of {tag}", { tag: row.tag ?? t("No tag") })}
                    aria-expanded={open}
                    tooltip={false}
                    onClick={() => toggle(key)}
                  />
                ) : (
                  <span />
                )}
                <Cell strong={row.tag != null} tone={row.tag == null ? "muted" : undefined}>
                  {row.tag ?? t("No tag")}
                </Cell>
                <Cell align="right" hide="mobile">
                  <Amount cents={row.value_cents} />
                </Cell>
                <Cell align="right" tone="muted">
                  {shareOf(row) === null ? "–" : formatPercent(shareOf(row) ?? 0, { share: true })}
                </Cell>
                <Cell align="right" tone="muted" hide="mobile">
                  {row.target_bp != null ? formatPercent(row.target_bp / 100) : "–"}
                </Cell>
                {/* In percentage points: the share less the target. */}
                <Cell align="right">
                  {row.target_bp != null && shareOf(row) !== null ? formatPoints((shareOf(row) ?? 0) - row.target_bp / 100) : "–"}
                </Cell>
                {investing ? (
                  <AmountCell>{row.suggested_cents ? <Amount cents={row.suggested_cents} /> : "–"}</AmountCell>
                ) : null}
              </Row>
              {open
                ? members.map((instrument) => (
                    <Row
                      key={instrument.id}
                      {...memberColumns}
                      label={instrumentName(instrument)}
                      onOpen={() => openHolding(holdingPath(instrument.id))}
                    >
                      <span />
                      <InstrumentGlyph instrument={instrument} />
                      <Cell>{instrumentName(instrument)}</Cell>
                      <AmountCell>
                        {valueOf.has(instrument.id) ? <Amount cents={valueOf.get(instrument.id) ?? 0} tone="muted" /> : "–"}
                      </AmountCell>
                    </Row>
                  ))
                : null}
            </Fragment>
          )
        })}
        {investing && data.unassigned_cents ? (
          <Row {...columns}>
            <span />
            <Cell tone="muted">{t("Without a target")}</Cell>
            <Cell hide="mobile" />
            <Cell />
            <Cell hide="mobile" />
            <Cell />
            <AmountCell>
              <Amount cents={data.unassigned_cents} />
            </AmountCell>
          </Row>
        ) : null}
      </List>
      {editing && targets.data ? <TargetsDialog tags={tags} targets={targets.data.targets} onClose={() => setEditing(false)} /> : null}
    </Sheet>
  )
}
