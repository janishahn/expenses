import { useId, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioAccount } from "../app/api-types"
import { formatShortDate } from "../app/format"
import { invalidatePortfolio, useDepots } from "../app/portfolio"
import { confirmDialog } from "../components/confirm"
import { Button } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { EmptyState } from "../components/ui/EmptyState"
import { Cell, List, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody } from "../components/ui/Panel"
import { Sheet } from "../components/ui/Sheet"
import { Switch } from "../components/ui/Switch"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"
import { useIsDesktop } from "../components/ui/layout-state"
import { Term } from "../components/ui/Term"
import { showToast } from "../components/ui/toast-store"
import { TERMS } from "../app/terms"

const DEPOT_COLUMNS: Columns = { columns: "minmax(0, 1fr) minmax(0, 1fr) 140px", mobileColumns: "minmax(0, 1fr) auto" }

// Adds a depot, or renames one with its archive, restore, and delete actions. A paper depot's
// bookings stay out of the portfolio's totals, net worth and the year summary.
export function DepotDialog({
  depot,
  onClose,
  onSaved,
}: {
  depot: PortfolioAccount | null
  onClose: () => void
  onSaved?: (depot: PortfolioAccount) => void
}) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [name, setName] = useState(depot?.name ?? "")
  const [institution, setInstitution] = useState(depot?.institution ?? "")
  const [paper, setPaper] = useState(depot?.kind === "paper")
  const [nameError, setNameError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: () =>
      apiFetch<PortfolioAccount>(depot ? `/api/portfolio/accounts/${depot.id}` : "/api/portfolio/accounts", {
        method: depot ? "PUT" : "POST",
        body: JSON.stringify({ name: name.trim(), institution: institution.trim() || null, kind: paper ? "paper" : "real" }),
      }),
    onSuccess: async (saved) => {
      await invalidatePortfolio(queryClient)
      onSaved?.(saved)
      onClose()
    },
  })
  const archive = useMutation({
    mutationFn: (action: "archive" | "restore") =>
      apiFetch<PortfolioAccount>(`/api/portfolio/accounts/${depot?.id}/${action}`, { method: "POST" }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const remove = useMutation({
    mutationFn: () => apiFetch(`/api/portfolio/accounts/${depot?.id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      showToast({ message: `Deleted ${depot?.name}.` })
      onClose()
    },
  })
  const pending = save.isPending || archive.isPending || remove.isPending
  const error = save.error ?? archive.error ?? remove.error
  const submit = () => {
    if (!name.trim()) {
      setNameError("Enter a name.")
      return
    }
    save.mutate()
  }
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !pending) onClose()
      }}
      title={depot ? "Edit depot" : "Add depot"}
      size="narrow"
      warning={paper ? "A paper depot stays out of all totals, net worth and the year summary." : undefined}
      footerStart={
        depot ? (
          <>
            <Button variant="ghost" disabled={pending} onClick={() => archive.mutate(depot.archived_at ? "restore" : "archive")}>
              {depot.archived_at ? "Restore" : "Archive"}
            </Button>
            <Button
              variant="danger"
              disabled={pending}
              onClick={async () => {
                const confirmed = await confirmDialog({ title: `Delete ${depot.name}?`, description: "This cannot be undone." })
                if (confirmed) remove.mutate()
              }}
            >
              Delete
            </Button>
          </>
        ) : undefined
      }
      footer={
        <>
          <Button variant="ghost" disabled={pending} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form={formId} disabled={pending}>
            {depot ? "Save" : "Add depot"}
          </Button>
        </>
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <FieldGrid narrow>
          <Field label="Name" error={nameError}>
            <TextField
              autoFocus={!depot}
              maxLength={120}
              value={name}
              placeholder="Savings plans"
              onChange={(event) => {
                setName(event.target.value)
                setNameError(null)
              }}
            />
          </Field>
          <Field label="Institution">
            <TextField maxLength={120} value={institution} placeholder="Consorsbank" onChange={(event) => setInstitution(event.target.value)} />
          </Field>
          <Field label={<Term label="Paper depot" definition={TERMS["Paper depot"]} />}>
            <Switch label="Paper depot" checked={paper} onCheckedChange={setPaper} />
          </Field>
        </FieldGrid>
      </form>
      {error ? <FieldError>{getApiErrorMessage(error, "Unable to save the depot.")}</FieldError> : null}
    </Dialog>
  )
}

// In the page header, like every other create action.
export function AddDepotAction() {
  const isDesktop = useIsDesktop()
  const [adding, setAdding] = useState(false)
  return (
    <>
      <Button variant="primary" icon={PlusIcon} aria-label="Add depot" onClick={() => setAdding(true)}>
        {isDesktop ? "Add depot" : "Add"}
      </Button>
      {adding ? <DepotDialog depot={null} onClose={() => setAdding(false)} /> : null}
    </>
  )
}

export function DepotsCard() {
  const depots = useDepots()
  const [editing, setEditing] = useState<PortfolioAccount | null>(null)
  if (depots.isLoading) return <LoadingBody label="Loading depots…" />
  if (depots.error || !depots.data) return <ErrorBody message="Unable to load depots." />
  const ordered = [...depots.data].sort((a, b) => Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at)))
  return (
    <>
      <Sheet body="flush">
        {ordered.length ? (
          <List flat label="Depots">
            {ordered.map((depot) => (
              <Row key={depot.id} {...DEPOT_COLUMNS} label={depot.name} dim={Boolean(depot.archived_at)} onOpen={() => setEditing(depot)}>
                <Cell>{depot.name}</Cell>
                <Cell tone="muted" hide="mobile">
                  {depot.institution}
                </Cell>
                <Cell align="right" tone="muted">
                  {depot.archived_at ? `Archived ${formatShortDate(depot.archived_at)}` : depot.kind === "paper" ? "Paper" : null}
                </Cell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>No depots yet</EmptyState>
        )}
      </Sheet>
      {editing ? <DepotDialog depot={editing} onClose={() => setEditing(null)} /> : null}
    </>
  )
}
