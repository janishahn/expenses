import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type { PortfolioInstrumentSettings, PortfolioInstrumentSettingsList, PortfolioTagTargets } from "./api-types"
import { PORTFOLIO_KEY, invalidatePortfolio } from "./portfolio"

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

type SettingsChange = Partial<Pick<PortfolioInstrumentSettings, "note" | "tag">>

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
