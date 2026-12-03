// A projection more than 10 % above its budget is over pace. One threshold, two states:
// "On pace" and "Over pace" (DESIGN.md, Glossary).
export const OVER_PACE = 1.1

export function paceState(ratio: number): "On pace" | "Over pace" {
  return ratio > OVER_PACE ? "Over pace" : "On pace"
}
