export const OVER_PACE = 1.1

export function paceState(ratio: number): "On pace" | "Over pace" {
  return ratio > OVER_PACE ? "Over pace" : "On pace"
}

export function overPace(projectedCents: number, budgetCents: number): boolean {
  return budgetCents === 0 ? projectedCents > 0 : projectedCents / budgetCents > OVER_PACE
}
