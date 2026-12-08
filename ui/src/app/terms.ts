// Definitions of the portfolio's Glossary terms (DESIGN.md, Copy and Glossary), opened from a label
// through the kit's Term. Keyed by the label they explain; one or two plain sentences that state
// the basis (before or after tax, which period). Pages show these and never word their own.
export const TERMS = {
  // Portfolio overview
  "Unrealized gain":
    "What you would gain by selling now: the value of the shares you hold minus what they cost, purchase fees included, the oldest shares counted as sold first. Before tax.",
  Gain: "The change in value over the range, leaving out the money you paid in or took out; the percent is its time-weighted return. Dividends count, and booked taxes and fees are already deducted.",
  "Time-weighted return":
    "How the holdings did over the range, whenever and however much you paid in, so it compares with an ETF or an index. After booked taxes and fees, and not annualized.",
  "Money-weighted return":
    "The rate your own money earned, counting when you paid it in and took it out. Ranges of a year or longer show it per year; shorter ones show it for the range.",
  "Max drawdown":
    "The deepest fall of the time-weighted return from an earlier high to a later low within the range.",
  "Net invested":
    "Money you paid in during the range minus money paid out to you: purchases, fees and taxes against sales and dividends. Shares transferred in or out count at their value that day, and bookings of a security before its first price count on that price's day.",
  Invested:
    "Money you paid in minus money paid out to you, since your first booking. Sales and dividends count as paid out, so a sale lowers it.",
  Comparison:
    "The chosen ETF's price change over the same range, from its first price if that comes later. An accumulating ETF's price includes its dividends; your return is after taxes and fees, the ETF's is not.",
  "Paper depot":
    "A depot for trying ideas or mirroring another depot. It counts only when chosen on its own, never in All depots, net worth or the year summary.",
  // Tags on Portfolio
  Invest: "Enter an amount to see how to split it across your tags so that each moves toward its target.",
  // Holding
  "Realized gain":
    "Sale proceeds minus what the sold shares cost, fees included, the oldest shares first. Before tax, and not the taxable gain: no partial exemption or loss offset.",
  "Average cost":
    "What you paid per share you hold: the cost of the shares you hold, purchase fees included, divided by their number. The oldest shares count as sold first.",
  "Yahoo symbol":
    "The Yahoo Finance listing the prices come from, such as EUNL.DE. It is shared by everyone who holds the security.",
  "Own price":
    "A price you entered for a day. It replaces the market price on that day and carries forward to later days without one.",
  "Fund type":
    "Sets the fund's tax-free share (Teilfreistellung) that the Vorabpauschale estimate uses.",
  Result: "The unrealized and realized gains before tax, plus the dividends after their tax.",
  TER: "The fund's yearly costs as a share of its value, from its factsheet. They are taken from the fund's price, never billed.",
  // Dividends
  "Gross dividends": "Dividends before the tax and fee deducted from each payment.",
  "Next 12 months, estimate":
    "The last 12 months' dividend per share before tax, times the shares you hold now. An estimate from your own bookings, not announced payouts.",
  // Year summary and Vorabpauschale
  Vorabpauschale:
    "A German advance tax on funds that pay out little or nothing. Each January it taxes a notional gain for the year before; it is credited when you sell.",
  Basiszins: "The base rate the finance ministry publishes each January. The Vorabpauschale is computed from it.",
  Taxable: "The Vorabpauschale after the fund type's tax-free share.",
  "Tax before allowance":
    "The taxable amount at 26,375 %, capital gains tax plus solidarity surcharge. Without church tax and before your saver's allowance (Sparerpauschbetrag), so the real charge is often lower or nothing.",
  "Booked tax": "The Vorabpauschale tax your bank actually debited in January of the next year.",
  // Bookings
  Gross: "Shares times price, before fees and tax.",
  Net: "The final amount on the statement: what left or reached your account, after fee and tax.",
  "Original cost": "What the transferred shares cost when first bought, so their gain counts from the real purchase.",
  "Originally bought": "When the transferred shares were first bought, so their lots stay in order.",
} as const

export type TermName = keyof typeof TERMS

// A Metric's label with its definition: `{ ...term("Gain"), value, detail }`.
export function term(name: TermName) {
  return { label: name, definition: TERMS[name] }
}
