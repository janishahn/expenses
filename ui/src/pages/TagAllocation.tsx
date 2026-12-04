import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioTagAllocation, PortfolioTagTargets } from "../app/api-types"
import { formatPercent } from "../app/format"
import { PORTFOLIO_KEY, decimalUnitsInput, invalidatePortfolio, parseScaled } from "../app/portfolio"
import { useAllInstrumentSettings, useTagTargets } from "../app/portfolio-reports"
import { TERMS } from "../app/terms"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Sheet } from "../components/ui/Sheet"
import { Term } from "../components/ui/Term"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"

// Phones drop the value and the target: the deviation says how far the share is from it.
const COLUMNS: Columns = {
  columns: "minmax(0, 1fr) 130px 64px 64px 80px",
  mobileColumns: "minmax(0, 1fr) 56px 72px",
}
const INVEST_COLUMNS: Columns = {
  columns: "minmax(0, 1fr) 130px 64px 64px 80px 130px",
  mobileColumns: "minmax(0, 1fr) 56px 72px auto",
}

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
      title="Targets"
      size="narrow"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={save.isPending || invalid.length > 0 || total > 10_000} onClick={() => save.mutate()}>
            Save targets
          </Button>
        </>
      }
    >
      <FieldGrid narrow>
        {tags.map((tag) => (
          <Field key={tag} label={tag} error={invalid.includes(tag) ? "Enter a share from 0 to 100" : null}>
            <TextField
              short
              inputMode="decimal"
              suffix="%"
              value={draftOf(tag)}
              onChange={(event) => setDrafts((current) => ({ ...current, [tag]: event.target.value }))}
            />
          </Field>
        ))}
        <Field label="Total">
          <span>{formatPercent(total / 100)}</span>
        </Field>
      </FieldGrid>
      {total > 10_000 ? <FieldError>Targets add up to more than 100 %</FieldError> : null}
      {save.isError ? <FieldError>{getApiErrorMessage(save.error, "Unable to save the targets.")}</FieldError> : null}
    </Dialog>
  )
}

// The real depots' value by the user's tags, each against its target, and where an amount to
// invest would go: to the largest shortfalls first.
export function TagAllocation() {
  const [investInput, setInvestInput] = useState("")
  const [editing, setEditing] = useState(false)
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
  return (
    <Sheet
      title="Tags"
      actions={
        <>
          <Term label="Invest" definition={TERMS.Invest} />
          <TextField
            short
            inputMode="decimal"
            suffix="€"
            placeholder="500"
            aria-label="Amount to invest"
            value={investInput}
            invalid={investInput.trim() !== "" && parseScaled(investInput, 2) === null}
            onChange={(event) => setInvestInput(event.target.value)}
          />
          <Button variant="ghost" size="small" disabled={!targets.data} onClick={() => setEditing(true)}>
            Targets
          </Button>
        </>
      }
      body="flush"
    >
      <ListHead {...columns}>
        <span>Tag</span>
        <Cell align="right" hide="mobile">
          Value
        </Cell>
        <Cell align="right">Share</Cell>
        <Cell align="right" hide="mobile">
          Target
        </Cell>
        <Cell align="right">Deviation</Cell>
        {investing ? <Cell align="right">Next</Cell> : null}
      </ListHead>
      <List flat label="Value by tag">
        {data.rows.map((row) => (
          <Row key={row.tag ?? "untagged"} {...columns}>
            <Cell strong={row.tag != null} tone={row.tag == null ? "muted" : undefined}>
              {row.tag ?? "No tag"}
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
              {row.target_bp != null && shareOf(row) !== null ? formatPercent((shareOf(row) ?? 0) - row.target_bp / 100, { signed: true, tenths: true }) : "–"}
            </Cell>
            {investing ? (
              <AmountCell>{row.suggested_cents ? <Amount cents={row.suggested_cents} /> : "–"}</AmountCell>
            ) : null}
          </Row>
        ))}
        {investing && data.unassigned_cents ? (
          <Row {...columns}>
            <Cell tone="muted">Without a target</Cell>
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
