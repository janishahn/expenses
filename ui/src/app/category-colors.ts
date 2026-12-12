import { useMemo } from "react"
import { useQuery } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type { CategoriesResponse } from "./api-types"

export function useCategoryColors(): (categoryId: number | null | undefined) => number | null {
  const { data } = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  return useMemo(() => {
    const slots = new Map((data?.categories ?? []).map((category) => [category.id, category.color]))
    return (categoryId) => (categoryId == null ? null : (slots.get(categoryId) ?? null))
  }, [data])
}

export const CHART_CATEGORIES = 7

export function foldCategories<T>(items: readonly T[], categoryId: (item: T) => number | null): { named: T[]; other: T[] } {
  if (items.length <= CHART_CATEGORIES) return { named: [...items], other: [] }
  const named = items.filter((item) => categoryId(item) !== null).slice(0, CHART_CATEGORIES)
  return { named, other: items.filter((item) => !named.includes(item)) }
}
