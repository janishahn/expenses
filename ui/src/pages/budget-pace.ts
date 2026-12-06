// A projected month total more than 10 % above its budget is over pace. One threshold, two states:
// "On pace" and "Over pace" (DESIGN.md, Glossary).
export const OVER_PACE = 1.1

export function paceState(ratio: number): "On pace" | "Over pace" {
  return ratio > OVER_PACE ? "Over pace" : "On pace"
}

// A zero budget has no ratio; any projected spending is over it.
export function overPace(projectedCents: number, budgetCents: number): boolean {
  return budgetCents === 0 ? projectedCents > 0 : projectedCents / budgetCents > OVER_PACE
}
