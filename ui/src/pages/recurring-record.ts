import { t } from "../i18n/messages"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch } from "../app/api"
import { useQueuedSave } from "../app/queued-save"
import { rulePayload, type IntervalUnit, type MonthDayPolicy, type RecurringResponse, type RecurringRule, type RulePayload } from "./recurring-rule"

export type Schedule = { unit: IntervalUnit; count: number; policy: MonthDayPolicy }
type RuleField = "name" | "amount" | "type" | "category" | "currency" | "repeats" | "starts" | "ends" | "post" | "weekends"

export function ruleFullView(ruleId: number): string {
  return `/recurring/${ruleId}/occurrences`
}

// The next four dates of a schedule; a saved rule previews from its next occurrence.
export function useUpcoming(start: string, schedule: Schedule & { skipWeekends: boolean }, anchor?: string) {
  return useQuery({
    queryKey: ["recurring", "preview", start, anchor ?? null, schedule.unit, schedule.count, schedule.policy, schedule.skipWeekends],
    queryFn: () =>
      apiFetch<{ occurrences: string[]; error?: string }>("/api/recurring/preview", {
        method: "POST",
        body: JSON.stringify({
          start_date: start,
          rule_anchor_date: anchor ?? null,
          interval_unit: schedule.unit,
          interval_count: schedule.count,
          month_day_policy: schedule.policy,
          skip_weekends: schedule.skipWeekends,
        }),
      }),
    enabled: Boolean(start),
    retry: 0,
  })
}

// Counts the list reads that follow a save, across every open view of every rule.
let listReads = 0

// A rule's edit state: each change saves at once, in order.
export function useRuleRecord(stored: RecurringRule) {
  const queryClient = useQueryClient()
  return useQueuedSave<RecurringRule, RulePayload, RuleField>({
    url: `/api/recurring/${stored.id}`,
    source: stored,
    toPayload: rulePayload,
    // The server moves the next occurrence when the start or automatic posting changes.
    reload: async () => {
      // Its own request: a list fetch already running would return the rule as it was.
      // The newest of these reads fills the list; an older fetch must not replace it.
      const turn = ++listReads
      const fresh = await apiFetch<RecurringResponse>("/api/recurring")
      if (turn === listReads) {
        await queryClient.cancelQueries({ queryKey: ["recurring"], exact: true })
        queryClient.setQueryData(["recurring"], fresh)
      }
      const saved = fresh.rules.find((entry) => entry.id === stored.id)
      if (!saved) throw new Error(t("Rule not found"))
      return saved
    },
    onSaved: () => void queryClient.invalidateQueries({ queryKey: ["recurring", stored.id] }),
    draftFields: ["name", "amount"],
  })
}
