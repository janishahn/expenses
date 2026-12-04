// Definitions of the portfolio's Glossary terms (DESIGN.md, Copy and Glossary), opened from a label
// through the kit's Term. Keyed by the label they explain; one or two plain sentences that state
// the basis (before or after tax, which period). Pages show these and never word their own.
export const TERMS = {
  // Portfolio overview
  Value:
    "The shares you hold times their latest price, in the depots shown. Unpriced holdings count as nothing, and no tax on a sale is deducted.",
  Today:
    "The change since the previous trading day's close, for the holdings priced on the latest price day. Prices are delayed.",
  Day: "The change since the previous trading day's close. Prices are delayed.",
  "Unrealized gain":
    "What you would gain by selling now: the value of the shares you hold minus what they cost, purchase fees included, the oldest shares counted as sold first. Before tax.",
  Gain: "The change in value over the range, leaving out the money you paid in or took out. Dividends count, and booked taxes and fees are already deducted.",
  "Gain for range":
    "The change in value over the chosen range, leaving out the money you paid in or took out. Dividends count, and booked taxes and fees are already deducted.",
  Return:
    "The time-weighted return over the range: how the holdings did, whenever and however much you paid in, so it compares with an ETF or an index. After booked taxes and fees, and not annualized.",
  "Time-weighted return":
    "How the holdings did over the range, whenever and however much you paid in, so it compares with an ETF or an index. After booked taxes and fees, and not annualized.",
  "Money-weighted return":
    "The rate your own money earned, counting when you paid it in and took it out. Ranges of a year or longer show it per year; shorter ones show it for the range.",
  "Max drawdown":
    "The deepest fall of the time-weighted return from an earlier high to a later low within the range.",
  "Opening value": "The value at the end of the day before the range starts.",
  "Closing value": "The value at the end of the range.",
  "Net invested":
    "Money you paid in during the range minus money paid out to you: purchases, fees and taxes against sales and dividends. Shares transferred in or out count at their value on that day.",
  Invested:
    "Money you paid in minus money paid out to you, since your first booking. Sales and dividends count as paid out, so a sale lowers it.",
  Comparison:
    "The chosen ETF's price change over the same range. An accumulating ETF's price includes its dividends; your return is after taxes and fees, the ETF's is not.",
  Unpriced:
    "A security you hold that has no price yet. It counts as nothing in every total until it has a Yahoo symbol or a price you set.",
  "Price date": "The latest price is from this day; there has been none since.",
  Closed: "Securities you sold completely, in every depot.",
  Depot: "An account that holds securities, usually one per broker.",
  "All depots": "Every depot except paper depots.",
  "Paper depot":
    "A depot for trying ideas or mirroring another depot. It counts only when chosen on its own, never in All depots, net worth or the year summary.",
  Kind: "The kind of security: stock, ETF, fund or ETC.",
  "Net worth": "Your bank balance plus the value of all depots, paper depots left out. Unpriced holdings count as nothing.",
  // Tags on Portfolio
  Share: "The tag's part of the value of all depots, paper depots left out.",
  Target: "The part of the value you want the tag to have.",
  Deviation: "The tag's share minus its target, in percentage points. Below zero means it is under its target.",
  Invest: "Enter an amount to see how to split it across your tags so that each moves toward its target.",
  Next: "Where the amount you entered would go: the largest shortfalls first, never past a target.",
  // Holding
  Lots: "Each purchase that still has shares left, with its own cost. A sale uses up the oldest lot first.",
  "Realized gain":
    "Sale proceeds minus what the sold shares cost, fees included, the oldest shares first. Before tax, and not the taxable gain: no partial exemption or loss offset.",
  Proceeds: "What a sale paid, after its fee and before tax.",
  Cost: "What the shares cost when bought, purchase fees included.",
  "Average cost":
    "What you paid per share you hold: the cost of the shares you hold, purchase fees included, divided by their number. The oldest shares count as sold first.",
  "Total gain":
    "Everything the security earned you since your first booking: unrealized gain, realized gain and dividends after their tax, minus the tax on its sales and its own tax bookings.",
  "Yahoo symbol":
    "The Yahoo Finance listing the prices come from, such as EUNL.DE. It is shared by everyone who holds the security.",
  "Own price":
    "A price you entered for a day. It replaces the market price on that day and carries forward to later days without one.",
  "Fund type":
    "Sets the fund's tax-free share (Teilfreistellung) that the Vorabpauschale estimate uses.",
  "Book split":
    "The market reported a split that this depot has not booked. Booking it multiplies the shares held by the ratio; until then shares and gains do not match the price.",
  Split: "New shares per old share: 4:1 turns one share into four at a quarter of the price. The value does not change.",
  // Dividends
  Dividends:
    "Dividends paid to you, after the tax and fee deducted from each payment. On the Dividends page for the chosen year; on a holding since your first booking.",
  "Gross dividends": "Dividends before the tax and fee deducted from each payment.",
  "Dividend tax": "The tax deducted from the year's dividend payments.",
  "Last 12 months, gross":
    "Dividends before tax received in the 12 months through today, for securities you still hold.",
  "Next 12 months, estimate":
    "The last 12 months' dividend per share before tax, times the shares you hold now. An estimate from your own bookings, not announced payouts.",
  "Yield on cost":
    "The next 12 months' estimate as a share of what the shares you hold cost. Not the yield on today's price.",
  // Year summary and Vorabpauschale
  Taxes: "Every tax booked in the year: on sales, dividends and purchases, the Vorabpauschale and others, minus refunds.",
  Fees: "Every fee booked in the year. Fees on purchases and sales are already inside the realized gain.",
  "Depot fees": "Fees booked on their own, not as part of a trade or a dividend.",
  "By kind": "The year's sales, realized gain and dividends per kind of security.",
  "Closed positions": "Securities the depots sold out of in the year, paper depots left out.",
  Result:
    "Realized gain plus dividends after their tax, minus the tax on the sales and the security's own tax bookings, over the whole time you held it.",
  "Tax on sales":
    "The tax on the sales and the security's own tax bookings, over the whole time you held it. Tax on dividends is already out of the dividends.",
  Vorabpauschale:
    "A German advance tax on funds that pay out little or nothing. Each January it taxes a notional gain for the year before; it is credited when you sell.",
  Basiszins: "The base rate the finance ministry publishes each January. The Vorabpauschale is computed from it.",
  Taxable: "The Vorabpauschale after the fund type's tax-free share.",
  Exempt:
    "The share of a fund's income that is tax-free (Teilfreistellung): 30 % for equity funds, 15 % mixed, 60 % real estate, 80 % foreign real estate, 0 % other.",
  "Tax before allowance":
    "The taxable amount at 26,375 %, capital gains tax plus solidarity surcharge. Without church tax and before your saver's allowance (Sparerpauschbetrag), so the real charge is often lower or nothing.",
  "Booked tax": "The Vorabpauschale tax your bank actually debited in January of the next year.",
  Debited: "When the bank takes the Vorabpauschale tax: in January of the next year.",
  // Bookings
  Gross: "Shares times price, before fees and tax.",
  Net: "The final amount on the statement: what left or reached your account, after fee and tax.",
  "Month net": "Money paid to you minus money you paid in the month. Paper depots count only when the list shows one alone.",
  Fee: "A fee booked on its own, such as a depot fee.",
  Tax: "A tax booked on its own, such as the Vorabpauschale. A refund is a negative amount.",
  "Shares transferred in":
    "Shares moved in from another depot without a sale. No money moves; the shares keep their purchase date and cost.",
  "Shares transferred out":
    "Shares moved out to another depot without a sale. No money moves; the shares keep their purchase date and cost.",
  "Original cost": "What the transferred shares cost when first bought, so their gain counts from the real purchase.",
  "Originally bought": "When the transferred shares were first bought, so their lots stay in order.",
} as const

export type TermName = keyof typeof TERMS

// A Metric's label with its definition: `{ ...term("Value"), value, detail }`.
export function term(name: TermName) {
  return { label: name, definition: TERMS[name] }
}
