import { t } from "../i18n/messages"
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
import { term } from "../app/terms"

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
    mutationFn: (account: PortfolioAccount) => apiFetch(`/api/portfolio/accounts/${account.id}`, { method: "DELETE" }),
    onSuccess: async (_, account) => {
      await invalidatePortfolio(queryClient)
      showToast({ message: t("Deleted {name}.", { name: account.name }) })
      onClose()
    },
  })
  const pending = save.isPending || archive.isPending || remove.isPending
  const error = save.error ?? archive.error ?? remove.error
  const submit = () => {
    if (!name.trim()) {
      setNameError(t("Enter a name."))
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
      title={depot ? t("Edit depot") : t("Add depot")}
      size="narrow"
      warning={paper ? t("A paper depot stays out of all totals, net worth and the year summary.") : undefined}
      footerStart={
        depot ? (
          <>
            <Button variant="ghost" disabled={pending} onClick={() => archive.mutate(depot.archived_at ? "restore" : "archive")}>
              {depot.archived_at ? t("Restore") : t("Archive")}
            </Button>
            <Button
              variant="danger"
              disabled={pending}
              onClick={async () => {
                const confirmed = await confirmDialog({ title: t("Delete {name}?", { name: depot.name }), description: t("This cannot be undone.") })
                if (confirmed) remove.mutate(depot)
              }}
            >{t("Delete")}</Button>
          </>
        ) : undefined
      }
      footer={
        <>
          <Button variant="ghost" disabled={pending} onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" type="submit" form={formId} disabled={pending}>
            {depot ? t("Save") : t("Add depot")}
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
          <Field label={t("Name")} error={nameError}>
            <TextField
              autoFocus={!depot}
              maxLength={120}
              value={name}
              placeholder={t("Savings plans")}
              onChange={(event) => {
                setName(event.target.value)
                setNameError(null)
              }}
            />
          </Field>
          <Field label={t("Institution")}>
            <TextField maxLength={120} value={institution} placeholder={t("Consorsbank")} onChange={(event) => setInstitution(event.target.value)} />
          </Field>
          <Field label={<Term {...term("Paper depot")} />}>
            <Switch label={t("Paper depot")} checked={paper} onCheckedChange={setPaper} />
          </Field>
        </FieldGrid>
      </form>
      {error ? <FieldError>{getApiErrorMessage(error, t("Unable to save the depot."))}</FieldError> : null}
    </Dialog>
  )
}

// In the page header, like every other create action.
export function AddDepotAction() {
  const isDesktop = useIsDesktop()
  const [adding, setAdding] = useState(false)
  return (
    <>
      <Button variant="primary" icon={PlusIcon} aria-label={t("Add depot")} onClick={() => setAdding(true)}>
        {isDesktop ? t("Add depot") : t("Add")}
      </Button>
      {adding ? <DepotDialog depot={null} onClose={() => setAdding(false)} /> : null}
    </>
  )
}

export function DepotsCard() {
  const depots = useDepots()
  const [editing, setEditing] = useState<PortfolioAccount | null>(null)
  if (depots.isLoading) return <LoadingBody label={t("Loading depots…")} />
  if (depots.error || !depots.data) return <ErrorBody message={t("Unable to load depots.")} />
  const ordered = [...depots.data].sort((a, b) => Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at)))
  return (
    <>
      <Sheet body="flush">
        {ordered.length ? (
          <List flat label={t("Depots")}>
            {ordered.map((depot) => (
              <Row key={depot.id} {...DEPOT_COLUMNS} label={depot.name} dim={Boolean(depot.archived_at)} onOpen={() => setEditing(depot)}>
                <Cell>{depot.name}</Cell>
                <Cell tone="muted" hide="mobile">
                  {depot.institution}
                </Cell>
                <Cell align="right" tone="muted">
                  {depot.archived_at ? t("Archived {shortdate}", { shortdate: formatShortDate(depot.archived_at) }) : depot.kind === "paper" ? t("Paper") : null}
                </Cell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{t("No depots yet")}</EmptyState>
        )}
      </Sheet>
      {editing ? <DepotDialog depot={editing} onClose={() => setEditing(null)} /> : null}
    </>
  )
}
