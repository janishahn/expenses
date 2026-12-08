import { t } from "../i18n/messages"
import { useMutation } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PhoneTab, PortfolioPreferences } from "../app/api-types"
import { useAuth, useModules } from "../app/auth"
import { Button } from "../components/ui/Button"
import { defaultTabs, destinations, phoneTabs } from "../components/ui/nav"
import { SettingRow } from "../components/ui/SettingsShell"
import { Sheet } from "../components/ui/Sheet"
import { Switch } from "../components/ui/Switch"
import { FieldError, Select } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"

type PreferencesUpdate = { expenses_enabled?: boolean; portfolio_enabled?: boolean; phone_tabs?: PhoneTab[] | null }

// Saves the user's module and tab bar choice, then reloads the signed-in user so navigation follows.
function useSavePreferences() {
  const { refreshAuthState } = useAuth()
  return useMutation({
    mutationFn: (update: PreferencesUpdate) =>
      apiFetch<PortfolioPreferences>("/api/portfolio/preferences", { method: "PUT", body: JSON.stringify(update) }),
    onSuccess: () => refreshAuthState(),
  })
}

export function ModulesCard() {
  const modules = useModules()
  const navigate = useNavigate()
  const save = useSavePreferences()
  const pending = save.isPending ? save.variables : {}
  return (
    <Sheet body="flush">
      <SettingRow label={t("Expenses")}>
        <Switch
          label={t("Expenses")}
          checked={pending.expenses_enabled ?? modules.expenses}
          // One module always stays on.
          disabled={save.isPending || !modules.portfolio}
          onCheckedChange={(checked) => save.mutate({ expenses_enabled: checked })}
        />
      </SettingRow>
      <SettingRow label={t("Portfolio")}>
        <Switch
          label={t("Portfolio")}
          checked={pending.portfolio_enabled ?? modules.portfolio}
          disabled={save.isPending || !modules.expenses}
          onCheckedChange={(checked) =>
            save.mutate(
              { portfolio_enabled: checked },
              {
                onSuccess: () => {
                  if (checked) showToast({ message: t("Portfolio is on"), action: { label: t("Open"), onClick: () => void navigate("/portfolio") } })
                },
              }
            )
          }
        />
      </SettingRow>
      {save.error ? <SettingRow label={<FieldError>{getApiErrorMessage(save.error, t("Unable to save the modules."))}</FieldError>} /> : null}
    </Sheet>
  )
}

const NO_TAB = ""

// The pages in the phone tab bar before More, in order. Choosing a page that already has a tab
// swaps the two.
export function TabBarCard() {
  const { user, aiFeatures } = useAuth()
  const modules = useModules()
  const save = useSavePreferences()
  const available = destinations(modules, aiFeatures)
  const tabs = phoneTabs(user?.phone_tabs, modules, aiFeatures).map((item) => item.tab)
  const shown = save.isPending && save.variables.phone_tabs !== undefined ? (save.variables.phone_tabs ?? defaultTabs(modules)) : tabs
  const choose = (slot: number, id: PhoneTab | typeof NO_TAB) => {
    const next: Array<PhoneTab | undefined> = [...shown]
    if (id === NO_TAB) next.splice(slot, 1)
    else {
      const taken = next.indexOf(id)
      if (taken >= 0) next[taken] = next[slot]
      next[slot] = id
    }
    save.mutate({ phone_tabs: next.filter((tab): tab is PhoneTab => tab !== undefined) })
  }
  const custom = Boolean(user?.phone_tabs)
  return (
    <Sheet
      title={t("Phone tab bar")}
      actions={
        custom ? (
          <Button variant="quiet" disabled={save.isPending} onClick={() => save.mutate({ phone_tabs: null })}>{t("Reset")}</Button>
        ) : undefined
      }
      body="flush"
    >
      {[0, 1, 2, 3].map((slot) => (
        <SettingRow key={slot} label={t("Tab {value}", { value: slot + 1 })}>
          <Select
            aria-label={t("Tab {value}", { value: slot + 1 })}
            value={shown[slot] ?? NO_TAB}
            // Tabs fill from the left, so only the first empty slot can take a page.
            disabled={save.isPending || slot > shown.length}
            onChange={(event) => choose(slot, event.target.value as PhoneTab | typeof NO_TAB)}
          >
            {/* The first tab is never empty. */}
            {slot > 0 ? <option value={NO_TAB}>{t("None")}</option> : null}
            {available.map((item) => (
              <option key={item.tab} value={item.tab}>
                {item.fullLabel ?? item.label}
              </option>
            ))}
          </Select>
        </SettingRow>
      ))}
      {save.error ? <SettingRow label={<FieldError>{getApiErrorMessage(save.error, t("Unable to save the tab bar."))}</FieldError>} /> : null}
    </Sheet>
  )
}
