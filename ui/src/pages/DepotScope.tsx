import { t } from "../i18n/messages"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { useNavigate } from "react-router-dom"
import type { PortfolioAccount } from "../app/api-types"
import { depotName } from "../app/portfolio"
import { Menu, MenuItem, MenuSeparator } from "../components/ui/Menu"
import { Pill } from "../components/ui/Pill"

// Which depots the page's figures cover: all depots (paper ones left out), one real depot, or one
// paper depot, listed after the real ones. The menu ends in the depots' settings.
export function DepotScope({ depots, depotId, onChange }: { depots: PortfolioAccount[]; depotId: number | null; onChange: (id: number | null) => void }) {
  const navigate = useNavigate()
  const byArchive = (a: PortfolioAccount, b: PortfolioAccount) => Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at))
  const real = depots.filter((depot) => depot.kind !== "paper").sort(byArchive)
  const paper = depots.filter((depot) => depot.kind === "paper").sort(byArchive)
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
