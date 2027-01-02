import { t } from "../i18n/messages"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { useNavigate } from "react-router-dom"
import type { PortfolioAccount } from "../app/api-types"
import { canChooseDepot, depotName, sortedDepots, useDepots } from "../app/portfolio"
import { Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { Menu, MenuItem, MenuSeparator } from "../components/ui/Menu"
import { Pill } from "../components/ui/Pill"

export function DepotScope({ depots, depotId, onChange }: { depots: PortfolioAccount[]; depotId: number | null; onChange: (id: number | null) => void }) {
  const navigate = useNavigate()
  const sorted = sortedDepots(depots)
  const real = sorted.filter((depot) => depot.kind !== "paper")
  const paper = sorted.filter((depot) => depot.kind === "paper")
  const item = (depot: PortfolioAccount) => (
    <MenuItem key={depot.id} checked={depotId === depot.id} onSelect={() => onChange(depot.id)}>
      {depotName(depots, depot.id)}
    </MenuItem>
  )
  return (
    <Menu
      label={t("Depot")}
      align="start"
      trigger={
        <Pill icon={BankIcon} set={depotId !== null} onClear={depotId !== null ? () => onChange(null) : undefined} clearLabel={t("Show all depots")}>
          {depotId === null ? t("All depots") : depotName(depots, depotId)}
        </Pill>
      }
    >
      <MenuItem checked={depotId === null} onSelect={() => onChange(null)}>{t("All depots")}</MenuItem>
      {real.map(item)}
      {paper.length ? <MenuSeparator /> : null}
      {paper.map(item)}
      <MenuSeparator />
      <MenuItem onSelect={() => navigate("/settings/depots")}>{t("Manage depots…")}</MenuItem>
    </Menu>
  )
}

export function PhoneDepotScope({ depots, depotId, onChange }: { depots: PortfolioAccount[] | undefined; depotId: number | null; onChange: (id: number | null) => void }) {
  const isDesktop = useIsDesktop()
  return !isDesktop && depots && canChooseDepot(depots, depotId) ? <DepotScope depots={depots} depotId={depotId} onChange={onChange} /> : null
}

export function RealDepotsNote() {
  const depots = useDepots().data
  return depots && canChooseDepot(depots, null) ? <Status>{t("All real depots")}</Status> : null
}
