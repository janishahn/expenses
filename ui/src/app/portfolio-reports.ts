import { t } from "../i18n/messages"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type { PortfolioFundType, PortfolioInstrument, PortfolioInstrumentSettings, PortfolioInstrumentSettingsList, PortfolioTagTargets } from "./api-types"
import { PORTFOLIO_KEY, invalidatePortfolio } from "./portfolio"

// Fund types with their partial exemption (Teilfreistellung) in percent.
export const FUND_TYPES: Array<{ value: PortfolioFundType; label: string; exempt: number }> = [
  { value: "equity", label: t("Equity fund"), exempt: 30 },
  { value: "mixed", label: t("Mixed fund"), exempt: 15 },
  { value: "real_estate", label: t("Real estate fund"), exempt: 60 },
  { value: "foreign_real_estate", label: t("Foreign real estate fund"), exempt: 80 },
  { value: "other", label: t("Other fund"), exempt: 0 },
]

export function fundTypeLabel(type: PortfolioFundType): string {
  return FUND_TYPES.find((entry) => entry.value === type)?.label ?? type
}

// Who owes a Vorabpauschale: a fund type set by the user, or an ETF, taken as an equity fund.
export function holdsFundType(instrument: Pick<PortfolioInstrument, "kind">): boolean {
  return instrument.kind === "etf" || instrument.kind === "fund" || instrument.kind == null
}

export const SETTINGS_KEY = [...PORTFOLIO_KEY, "instrument-settings"] as const

export function useInstrumentSettings(instrumentId: number) {
  return useQuery({
    queryKey: [...SETTINGS_KEY, instrumentId],
    queryFn: () => apiFetch<PortfolioInstrumentSettings>(`/api/portfolio/instruments/${instrumentId}/settings`),
  })
}

// Every security's settings, for the tags already in use.
export function useAllInstrumentSettings() {
  return useQuery({
    queryKey: SETTINGS_KEY,
    queryFn: () => apiFetch<PortfolioInstrumentSettingsList>("/api/portfolio/instrument-settings"),
  })
}

type SettingsChange = Partial<Pick<PortfolioInstrumentSettings, "note" | "tag" | "fund_type">>

// Saves only the fields given; the reports that use them refresh.
export function useUpdateInstrumentSettings(instrumentId: number) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (change: SettingsChange) =>
      apiFetch<PortfolioInstrumentSettings>(`/api/portfolio/instruments/${instrumentId}/settings`, {
        method: "PATCH",
        body: JSON.stringify(change),
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData([...SETTINGS_KEY, instrumentId], saved)
      return invalidatePortfolio(queryClient)
    },
  })
}

export function useTagTargets() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "tag-targets"],
    queryFn: () => apiFetch<PortfolioTagTargets>("/api/portfolio/tag-targets"),
  })
}
