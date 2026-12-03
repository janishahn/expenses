import { useQuery } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type { CategoriesResponse } from "./api-types"

// Each category's stored palette slot, for records that carry only a category id. The options
// list includes archived categories, so every id a record can hold is in it.
export function useCategoryColors(): (categoryId: number | null | undefined) => number | null {
  const { data } = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  const slots = new Map((data?.categories ?? []).map((category) => [category.id, category.color]))
  return (categoryId) => (categoryId == null ? null : (slots.get(categoryId) ?? null))
}

// Charts and legends name at most this many categories; the rest share one grey Other.
export const CHART_CATEGORIES = 7

// Splits categories, largest first, into those a chart names and those it folds into Other.
// Uncategorized is grey like Other, so it joins Other whenever there is one.
export function foldCategories<T>(items: readonly T[], categoryId: (item: T) => number | null): { named: T[]; other: T[] } {
  if (items.length <= CHART_CATEGORIES) return { named: [...items], other: [] }
  const named = items.filter((item) => categoryId(item) !== null).slice(0, CHART_CATEGORIES)
  return { named, other: items.filter((item) => !named.includes(item)) }
}
