# Expenses Web Design

These are rules, not suggestions. When a rule and a page disagree, the page is
wrong. Code and tests define feature behavior; this document defines how the
web app looks, moves, and reads.

The app uses bundled Phosphor icons and never loads remote assets.

## Principles

1. Dense and quiet. Content carries the hue; chrome is gray.
2. Depth comes from tone, not lines or shadows. Only floating layers cast shadows.
3. One way to do each thing. One selection style, one card anatomy, one menu.
4. The UI does not narrate itself. Labels name things; they do not explain them.
5. Motion only confirms an action or explains where something came from.

## Frame and Navigation

- The sidebar sits on the canvas. Page content sits in one inset panel, 8px from
  the window edge.
- The app-name menu at the top of the sidebar holds Settings, Admin, and Sign
  out.
- Primary navigation: Dashboard, Transactions, Budgets, Insights, Forecast.
  Transactions has one sub-item, Uncategorized, with its count; it hides at
  zero. Trash lives in the Transactions ⋯ menu. Portfolio follows Forecast as
  one entry. Collapsible groups: Manage
  (Recurring, Templates, Rules, Categories, Tags) and Tools (What If, Reconcile,
  Reports, Digest, Assistant). A collapsed group still lists the current page.
- Portfolio, Settings, and Admin have pages of their own, so there the sidebar
  becomes a rail: the labels leave, and the section's pages take their place,
  under the section's name. The sidebar is 220px wide in both states and every
  icon keeps its position, so neither the page nor the navigation moves. A
  tooltip names each icon, Uncategorized shows its count, a closed group keeps
  its caret, and Settings and Admin mark the app-name icon. Long names end in
  an ellipsis.
- The Portfolio section lists Overview, Activity, Dividends, and Year summary,
  then, with more than one depot or a paper one, Depots: All depots, each
  depot, and Manage depots…. The chosen depot carries a check and stays chosen
  between the pages; Year summary covers every real depot, so there none is
  checked and choosing one opens its overview. In the tab picker its pages read Portfolio activity,
  Portfolio dividends, and Portfolio year.
- Each user switches two modules, Expenses and Portfolio, in Settings ›
  Modules; at least one stays on. Navigation, routes, and settings sections
  follow the switches. With the portfolio alone, the sidebar lists Portfolio,
  Activity, Dividends, Year summary, and the depots at the top level, and `/`
  opens the portfolio.
- Every page starts with a 44px header bar: title or breadcrumb on the left,
  contextual actions on the right. An optional 40px view row below holds, left
  to right: page views as a segmented control (such as Commitments/Audit on
  Recurring), the period control, then filter pills; the Filter button and
  sort menu sit at the right end. No H1, hero, page intro, or tab strip.
- Create actions are contextual. On desktop "Add transaction" lives on
  Transactions; there is no global compose button and the dashboard has no
  create action. On mobile a round + at the bottom right of Dashboard and
  Transactions opens it, as in the iOS app.

## Depth and Surfaces

Four levels, from back to front:

| Level | Token | Use |
| --- | --- | --- |
| Canvas | `canvas` | Window background, sidebar |
| Panel | `panel` | The inset page panel |
| Sheet | `sheet` + `edge` ring | Cards, lists, peek, metric strip |
| Float | `float` + shadow | Menus, popovers, tooltips, dialogs, sheets, bulk bar |

- In-flow surfaces never cast shadows. A sheet gets only the 1px `edge` ring.
- No row dividers. Day bands and card headers separate content by tone.
- Hairlines (`line-soft`) are allowed only between metric-strip columns, above a
  dialog footer, and between menu groups.
- Never nest a sheet in a sheet.
- Radius: 12px panels and cards, 10px floating layers, 8px controls, 6px chips.
  Fully round shapes only for switches, dots, and avatars.
- The Assistant's change card and composer are 16px: the 8px radius of the button
  in their corner plus the 8px gap around it, so both corners share a centre.
- A card pads its content evenly: without a header, its top matches its bottom.
  A row's hover or selection fill stays inside its surface's rounded corners.
- A control alone in a row cell is centred by the row, never set on a line of text.

## Color

Hue belongs to data. Chrome is ink and gray. Blue appears only as the focus ring,
checked checkboxes, and text links. Red appears only for problems: over budget,
overspent, failed, destructive.

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `canvas` | `#eaeae7` | `#11100e` | Window, sidebar |
| `panel` | `#f5f5f3` | `#181715` | Page panel |
| `sheet` | `#ffffff` | `#1f1d1a` | Cards, lists, peek |
| `day` | `#f2f2f0` | `#292723` | Day bands, receipt preview, map placeholder |
| `float` | `#ffffff` | `#262420` | Floating layers |
| `seg-bg` | `#ececea` | white at 6% | Segmented control track, the Assistant's question bubble |
| `ink` | `#1c1c1a` | `#eeebe6` | Primary text, primary button fill |
| `ink-2` | `#55554f` | `#bdb8af` | Secondary text, labels, all text on canvas |
| `ink-3` | `#6b6b65` | `#a09a91` | Tertiary text and icons. Never on canvas. |
| `control-edge` | `#86867f` | `#77726a` | Checkbox, switch, and field boundaries |
| `income` | `#18704a` | `#4cc38a` | Income amounts |
| `over` | `#b83a26` | `#f07a63` | Over budget, errors, destructive |
| `focus` | `#3b5bdb` | `#7c95ff` | Focus ring, checked state, links |
| `on-over` | `#ffffff` | `#181715` | Text and icons on an `over` fill, such as a destructive button |
| `on-focus` | `#ffffff` | `#181715` | Text and icons on a `focus` fill, such as a checked checkbox |
| `hover` | ink at 3.5% | white at 4% | Hover fill |
| `selected` | ink at 7% | white at 8% | Selected row, active nav, active segment |
| `band` | ink at 7% | white at 8% | Forecast and scenario ranges in charts |
| `saved` | `income` at 10% | `income` at 12% | Area where income exceeds expenses |
| `overspent` | `over` at 10% | `over` at 12% | Area where expenses exceed income |
| `rec` | budget fill at 38% on `sheet` | budget fill at 38% on `sheet` | Recurring share in charts, weekday bars |

Light is near-neutral; dark is warm. Both are authored, not inverted. Text must
reach 4.5:1 on every surface it can appear on. Light `ink-3` misses that on
canvas, so `ink-3` is never used there.

Category colors are stored identity. Each category keeps one palette slot
(1–8) everywhere, on web and iOS; `color` comes from the API, and records that
carry only a category id look it up in the category options, which include
archived categories. A new category takes the slot least used by active
categories of its type, the lowest on a tie. Create and edit show the eight
swatches, so the user can choose another. Two categories may share a slot;
their names tell them apart. Each slot reaches 3:1 against `sheet` as an icon
glyph and as a chart mark.

Charts and legends that list categories name the seven largest by value and
fold the rest, with Uncategorized, into one Other in `cat-other`. The chart's
table keeps every category with its exact amount.

| Slot | Name | Light | Dark |
| --- | --- | --- | --- |
| 1 | Indigo | `#5563d1` | `#7b86e8` |
| 2 | Green | `#278a5c` | `#45b882` |
| 3 | Orange | `#c75f2a` | `#ec8a57` |
| 4 | Pink | `#c2508a` | `#d872a6` |
| 5 | Teal | `#21879c` | `#45b5cc` |
| 6 | Ochre | `#a8801a` | `#e0bb4a` |
| 7 | Violet | `#7a5bd0` | `#9a80e6` |
| 8 | Brown | `#9a6a22` | `#c99645` |
| Other | Gray | `#86867f` | `#77776f` |

These tokens, the money colors, and number formatting are shared with iOS.

## Type and Numbers

- System font stack everywhere. No monospace, including amounts.
- Sizes come from the `--text-*` tokens only: 12px metadata, 13px body and
  controls, 14px Assistant answers and mobile sheet menus, 16px detail title
  and touch fields, 22px metric value, 26px entry and detail amount. Print uses
  the `--print-text-*` tokens.
- Weights 400, 500, and 600 only. Selection and current state never change the
  weight.
- Sentence case. No uppercase labels.
- Amounts use tabular figures. Expenses are ink with no sign. Income is
  `income` with a leading `+`. Never color an expense red.
- Signs touch the figure: `+` for income and increases, `−` (U+2212) for
  negatives and decreases ("−1.699 €", "+5 %").
- Percent is the number, a no-break space, then `%` ("43 %", "80 % range"). A
  non-zero share that rounds to 0 reads "<1 %".
- A range is one figure ("51.102–57.164 €") and never wraps. Amounts never
  truncate; a row drops a column before it cuts an amount.
- Numbers come from `ui/src/app/format.ts` (`formatAmount`, `formatSigned`,
  `formatPercent`, `formatRatio`). Pages never build them by hand.
- Share counts and security prices are exact and never round
  (`formatQuantity`, `formatPrice`): a price keeps at least two decimals and
  every further one it has ("0,3125 €").
- Phosphor regular icons in three sizes, from the `--icon-*` tokens and
  `ICON_SIZE`: 16px in chrome, including the `+` in buttons; 20px in the
  mobile tab bar; 12px only for the ✕ in pills and chips and the swap glyph
  of a column-head switch. The checkbox's check
  mark belongs to its 14px box and stays at 10px.

## Controls

- Primary button: `ink` fill, inverted text. One per view at most; each open
  Assistant change card has its own.
- Secondary controls: ghost or `sheet` with the `edge` ring. Never colored.
- Segmented controls and active nav use the `selected` tone.
- Period and month labels have a caret to show they open a picker. Keep the
  month arrows in place and disable them outside a single calendar month.
- Sort menus list the sort keys, then a separator and two direction items
  named for the active key: Highest first and Lowest first, A to Z and Z to A,
  Oldest first and Newest first. Each key keeps its own direction. The pill
  shows the key with a direction icon.
- Selection has one look: the `selected` tone fill. No colored rings, left
  borders, or bold text for selection.
- Focus is separate from selection: a 2px `focus` ring on `:focus-visible` only.
- Hover is the `hover` tone, gated by `(hover: hover) and (pointer: fine)`.
  `:active` shows the same tone on every input, so a tap gets feedback the
  moment the finger lands.
- Icon-only buttons have an accessible name and a tooltip with the same text.
- A filter pill counts its set values in a small badge ("Filter" 2) and names
  them in its accessible name ("Filter, 2 tags"). Where chips beside it show
  each filter, the pill has no count.

## Lists

- Every ledger is a complete, flat list in one sheet. Day bands group rows by
  date and show the day's net.
- One row height per layout: 36px desktop, 44px mobile. Single line always,
  with two exceptions on mobile, where one line would cut both texts: a
  suggested match in Reconcile and a budget take two.
- Desktop columns in order: checkbox (on hover), category glyph, title, category,
  tags (two, then `+N`), markers (receipt, location, reimbursed), amount.
- A reimbursed expense's amount is its net after reimbursements, with the charged
  amount struck through and muted before it. Reimbursement income is `ink-3` and
  carries the reimbursed marker, since its expense already counts it. Day bands
  use the same rules, so a day's rows add up to its band.
- Columns drop by container width: tags and markers first. Beside the peek on a
  laptop screen (a list under 560px) the category drops too and the amount takes
  the width it needs. A row drops a column before it cuts a name to a few
  characters. Mobile rows show glyph, title, and amount only; the charged amount
  drops, and the reimbursed marker moves before the amount.
- A column head may switch its column between two ways of showing one
  figure, such as a gain in percent or in euros: the head is a button with a
  swap glyph, each cell shows one figure, and the choice is kept per browser.
- No per-row buttons. Row actions live in the context menu; multi-row actions
  live in the floating bulk bar that appears with a selection.
- Triage queues are the one exception: Uncategorized, Reconcile, and rule
  suggestions show their accept and reject actions on each desktop row, so a
  queue can be cleared without opening anything. On mobile, and in a list
  narrowed under 560px by the peek, these actions live in the peek.
- Clicking a row opens the peek. Back restores scroll position and selection.
- Non-ledger lists (budgets, recurring, rules, categories, tags, templates) use
  the same sheet, row height, and bands. Bands name the group and carry its
  total on the right ("Monthly 1.251 of 1.610 €", "Expenses 1.460,61 € per
  month"). Column labels appear in a band only when values would be ambiguous
  without them.
- A list that scrolls by itself and is split into pages keeps its footer at the
  bottom edge on desktop, so Next stays under the pointer.
- Short removable lists inside a peek or card (snapshots, adjustments, tag
  chips) show a ✕ on row hover instead of a menu.

## Detail and Editing

- The peek is a 440px sheet docked beside the list, in flow, without a shadow.
  Its bar shows the breadcrumb, an expand button, ⋯, and close. Expand opens the
  full view with the same content. Esc or close dismisses the peek.
- On mobile the peek is a full-screen push with a back button and no breadcrumb.
- Content order: title, amount, properties grid, Notes, Location map, Receipts.
- Properties use a 92px label column: Type, Date, Category, Tags, Location,
  Reimbursed (linked records), Net. Rare properties appear only once set and are
  added from ⋯. Bank ("Girokonto", linking to Reconcile) appears only on a
  transaction matched to, or created from, a statement row, with Booked ("22
  Oct") beside it when the bank booked it on another day.
- Values edit in place. Pickers open as popovers anchored to the value. Changes
  save immediately. A failed save keeps the entered value and shows the error at
  that field.
- Every entity peek uses the same order: name, headline amount with its cadence
  or limit in `ink-2`, properties, then titled sections (Cost, Upcoming, Posted,
  Matches). A section that lists records ends in a link to the full list.
- The full view is the peek's content at page width: a main column for the
  title, amount, notes, and record-specific sections, and a 320px properties
  column on the right. Below 720px it collapses to one column.
- The transaction full view keeps the tracked details together instead. The
  main column holds the title, amount, properties, Notes, and record-specific
  editors (such as reimbursement allocation). A 360px side column holds the
  Location map, then Receipts. Each column keeps its content and order for
  every transaction; a missing location or receipt only shortens the side
  column. Below 720px it collapses to one column in the same order.
- Merging is a ⋯ action ("Merge into…") that opens a dialog with the target
  picker, the affected record counts, and the consequence line.

### Receipts and maps

Receipts are provenance: kept so the record can be checked later, rarely
needed at a glance. They come last and stay small. A receipt is shown whole,
never cropped or stretched. A map fills its box by cropping around the pin.

- Receipts section: a heading with Upload, then a preview of the first file at
  full column width, its height taken from the file's aspect ratio up to 240px,
  fitted on `day` with 12px inset. Below it, the file name, size, and ⋯
  (Download, Replace, Remove). Several files add "1 of N" to the heading and a
  strip of 30×40 thumbnails. Clicking the preview opens the viewer.
- No receipt: the heading and a single dashed drop row ("Drop a receipt or
  choose a file"; "Add a receipt" on mobile). Never a large empty target.
- Viewer: a large dialog (bottom sheet on mobile) with the file name, size,
  previous and next, zoom out, Fit, zoom in, Download, and close. It loads the
  original file; previews and thumbnails use the server thumbnail.
- PDFs: the viewer uses the browser's built-in PDF viewer. Previews and
  thumbnails show a PDF icon, since the server makes no PDF thumbnail.
- Map: full column width, 180px tall, centered on the pin. Tiles follow the
  theme, and the attribution stays visible. The Location property shows the
  coordinates; there is no place-name lookup. No location, no map: the Location
  property reads None.
- The peek and mobile full view use the same sections in the same order.

### Create dialogs

All create actions open the same dialog: centered on desktop, a bottom sheet on
mobile. The header holds the Expense/Income segmented control when the record
has a direction. Amount comes first in the large entry style, then the name,
then chips for the remaining properties; a set chip shows its value with the
`selected` fill. Previews of derived values (next dates, matched count) sit in
one muted line below the chips. The footer holds Cancel and the ink create
button named for the record ("Add transaction", "Add budget"). A failed
create outlines each invalid field, and the footer shows the first error
beside the buttons, or above them on mobile. Errors never move the buttons.

Closing a create dialog or the booking dialog discards the entry at once,
without a question.

Add transaction also shows template chips above the amount and Notes below the
chips. Once a title is typed, up to three earlier titles that match take the
place of the templates; picking one fills the title and its category, never the
amount. The date chip offers Today, Yesterday, and the day before, which set the
date and close, above the date field.

## Charts

Every chart is a `ChartCard`:

- 44px header: plain-noun title on the left. Controls on the right in fixed
  order: a view segmented control that changes how the chart draws (Value |
  Return), the range segmented control, then ⋯ (Show as table, Open in
  Insights, Hide from dashboard, plus chart-specific toggles).
  On mobile or in narrow cards, ranges with more than four options take one
  compact row below the title. The view control stays beside the title.
  If the ranges cannot fit with full touch targets, the selected range opens
  a menu of all options.
- A quiet button may end the legend when it sets up what the legend shows
  (Compare with… on the portfolio return).
- An optional lead line under the header holds the card's figure with its
  change and window, when a range changes them. On desktop the figure stays in
  the header and the lead carries only the change.
- Body below, then an interactive legend. Hovering a legend item or a mark
  focuses that category and dims the others to 22% opacity.
- A floating tooltip shows the exact values. It follows the pointer without
  animating its position, and stays inside the screen; a long label wraps,
  amounts never do.
- X-axis labels keep their measured width apart. The first and last sit on the
  plot's edges, and a label that would touch one is left out.
- Clicking a mark opens the ledger filtered to that slice, with a breadcrumb such
  as "Dashboard › Travel" and the period in the period pill. On touch, the first
  tap shows the tooltip with a Transactions link. Other, which no ledger filter
  can show, only shows its tooltip.

Chart styles:

- Spending by category: one stacked horizontal band per period, 1px gaps between
  segments, period total at the right.
- Balance: an `ink` line for actual balances; the likely projection dashed in
  `ink-3`; the forecast's 80 % range (p10 to p90) as a `band` area; a dotted
  vertical mark at today; a hover guide line. The legend reads Actual, Likely,
  80 % range. The tooltip shows the likely value and the range for projected
  months. The card title carries the likely end value ("likely 31.690 € in
  Apr"). ⋯ holds "Show forecast range" (on by default) and "Open in Forecast".
- Forecast and What If use the same balance anatomy, without actual balances.
  Forecast draws Likely in `ink` and Recurring only as a thin solid `ink-3`
  line, so it never reads as a dashed projection. What If draws the scenario
  in `ink`, the baseline dashed in `ink-3`, and shades the difference between
  them with `band`.
- Pace (budget burndown): actual cumulative spend in `ink`, the budget as a
  flat line dashed in `ink-3`, today mark. While the month runs, a dashed `ink`
  line leads from today's spend to the projected month total on the last day;
  the tooltip and table show the projection on that day only.
- Category share: a donut with the total in the center and a legend table that
  lists the amount and percentage. A card under 460px wide takes the 120px
  ring and lists names and percentages, so names never vanish; the tooltip and
  table keep the amounts.
- Budgets: neutral fill, `over` when over budget. While the month runs, an `ink`
  tick at the projected month total with a 1px `sheet` outline, so it shows on
  a fill that reaches it; nothing projected draws no tick.
- Income and expenses: an `income` line and an `ink` line with the gap between
  them filled in `saved` where income is higher and `overspent` where expenses
  are. The month in progress is dashed and unfilled. The title carries the
  saved share ("41 % saved"), or the overspent share when it is negative.
- Recurring split: monthly stacked columns, at most 26px wide, with spending
  posted by recurring rules in `rec` at the bottom and other spending in
  `ink-2` on top.
- Month grid: one row per category or tag and one column per month, 22px cells with 3px gaps and a 4px radius, then a
  Total column and a change column. Each row is tinted with its category color
  (tags and other uncolored rows use `ink-2`), from 10% for the row's lowest
  full month to 75% for its highest, mixed onto `sheet`. A month with nothing
  uses `track`. Shading compares months within a row only, and the legend says
  so. Budget history uses the same grid with 16px squares: `rec`-toned when
  within the budget, `over` when over, and an empty outline for months before
  the budget existed. Its legend reads Within, Over, In progress, and No
  budget, and names Over and No budget only when a cell shows them.
- Day calendar: 53 week columns by 7 weekday rows of square cells. Five fixed
  amount steps from `track` to `ink` at 82%, with the euro range of each step
  in the legend. On mobile the most recent weeks show and older weeks are
  clipped on the left.
- Portfolio value: an `ink` line for the value and Invested as an `ink-3` step
  line, the gap between them filled in `saved` where the value is above
  Invested and `overspent` where below, so a sale that lowers both reads as
  money taken out; the legend adds "Above invested" and "Below invested" for
  the sides the range reaches. Range control 1D, 1W, 1M, YTD, 1Y, Max, Custom; 1D and 1W draw delayed
  intraday values, the others daily ones. Long ranges draw at most about 600
  real points, never interpolated ones. An axis of months across more than a
  year names the year at January. Custom takes From and To dates in the view
  row, starting as the range shown before it. The view control Value | Return
  (kept in the URL) draws Return as the time-weighted return in `ink` and the
  comparison's price return in a category color ("MSCI World (EUNL), price" in
  the legend). Its lead gives the range's time-weighted
  return and the comparison's ("+5,0 %", "against +7,2 % for MSCI World
  (EUNL), price"); its legend ends in Compare with…, a menu of five ETF presets,
  None, and Other ISIN…, which alone opens a dialog for the ISIN. Value's meta names the money
  invested at the range's end ("Invested 32 134,77 €"; in the lead on mobile). Return is disabled on 1D, which has no closes to draw
  a return from; the choice stays in the URL for the next range.
- Price: an `ink` line of one security's price with the same ranges, buys as
  `ink` dots and sells as `ink` rings on their day's price, and the average
  cost per share held as a dashed `ink-3` level (not on 1D and 1W, and not
  while a split is pending, when the quotes count other shares). The legend
  reads Price, Average cost, Buy, Sell, with Buy or Sell only when the range
  draws one; the table lists each day's bookings. A security that never had a
  price shows "No prices yet" without the range control.
- Dividends: monthly or yearly stacked columns by security, the seven largest
  named by size in palette order, Other on top; the table adds a Total
  row.
- Allocation: a donut by Holding, Kind, or Depot (a segmented control in the
  header; no Depot while one depot is chosen), with the seven largest slices and Other; the table lists every
  slice. Holdings and depots take palette colors by size, so named slices
  never share one. Selecting a holding opens it.
- Returns: one signed column per month (the latest twelve) or year, the
  time-weighted return in `income` above a zero line and in `ink-2` below it,
  the period in progress inside the dashed outline. On desktop, months are a
  grid instead: a row per year, newest first, Jan–Dec and the year's return as
  signed figures (the corner gives "%"), gains in `income`, losses in `ink-2`,
  the month in progress outlined. The tooltip gives the gain
  and the return; the table lists every period with both, newest first.
- Net worth: Net worth in `ink`, Portfolio and Balance in two category colors,
  from the first booking, on the Dashboard while both modules are on. Holdings
  without a price count as nothing, so the lead names them ("Excludes 1
  unpriced holding").
- Line and column charts label their vertical scale in the plotted unit.
  Hide amounts masks those labels too.

Data integrity:

- Every chart answers a financial question, shows units, and keeps exact values
  in tooltips or "Show as table".
- The current month is in progress. Columns and bands keep its fill inside
  one 1px dashed `ink-2` outline, month-grid cells keep their fill inside that
  outline, and the legend names it "In progress". Keep it out of shading
  scales and averages, and never compare it with full months. Change columns compare the last full month with the average of full
  months ("Sep vs avg").
- A row with values in fewer than half of its full months is irregular; its
  change column shows "–". Mobile drops the change column, so the tooltip and
  table carry it.
- Months before the records start take no slot. A series with no data leaves
  the legend. A breakdown drops categories with nothing in them.
- Recurring means posted by a recurring rule. Day-level charts use the booking
  date, never the time, because generated transactions carry a placeholder
  time.
- Provide a nonvisual equivalent and a one-line empty state.
- Color never carries meaning alone; pair it with labels, legend text, or names.
- Never imply flows, causation, or certainty the data does not contain.
- Privacy mode keeps the layout and hides values in tooltips and accessible
  names. Security prices hide with amounts; share counts stay visible.

## Pages

Each page is a metric strip (optional), cards or one list, and a peek. The
pages below fix the structure; the current pages show the content. A metric
strip under 600px wide, on a phone or beside a peek, takes two columns; its
figures never shrink below 16px.

- **Dashboard.** Strip: Balance, Income, Spent, Net, Budget pace (the state,
  with the projected total as its detail, while the month runs). Each change
  names its window. Then Balance and Recent side by side, Spending by category full width, Category share and
  Budgets side by side, Durable purchases. The header holds
  the privacy toggle. On mobile a summary card replaces the strip: Spent with its
  comparison, the overall budget (bar, left, projected total) when one
  is set, then Balance, Income, and Net in one row, which wraps when the amounts
  are too wide for it. Then Budgets, Recent,
  Balance, Spending by category, Category share as a small ring with its five
  largest shares, and Durable purchases. With the portfolio on too, Net worth
  follows Balance and Recent (Balance on mobile), with Open in Portfolio and
  Hide from dashboard in ⋯, once a real depot has held a priced value or holds
  an unpriced security. A tag filter reaches
  every card but the balance and net worth: durable purchases follow it, and
  Budgets and the budget pace hide, since a budget covers all of a category's
  spending.
- **Printing Transactions.** ⋯ › Print… and Cmd+P load every row for the
  current period and filters, then open the print dialog with a paper ledger:
  the app name and print time, the title, period, and filters, then a
  Description, Category, and Amount table whose headings repeat on each page,
  with day rows that never split across pages, and the server's Spent, Income,
  and Net under a double rule. Paper is always light, and hidden amounts stay
  hidden.
- **Budgets.** View row: month control. Strip: Overall budget, Spent, Left,
  Projected (while the month runs). Overall pace chart. One list with Monthly
  and Annual bands; each row shows the bar with the projected tick and "left"
  or "over", with "Over pace" under it while the month runs; a row adjusted for
  the month carries a sliders flag ("Adjusted from 450 €"). On mobile the bar
  sits below the name with the budget's amount at its end. The peek shows the
  amount, Usually when adjusted, Applies to, Projected (while the month runs,
  in `over` when over pace), daily allowance, the pace chart, and top spending
  days. The Dashboard's Budgets rows show the same tick and "Over pace", and
  open their budget's peek in the Dashboard's month.
- **Forecast.** View row: horizon and model segmented controls. Strip: balance
  at the horizon with its 80 % range, average monthly net, and Below zero (the
  first month at risk, "Today" when the balance is already below zero, or "Not
  expected"). Balance chart with the recurring-only line, an ⓘ ("Forecast
  model") whose click or tap describes the model, and a lead note with what is still expected this month ("Includes
  −732,23 € still expected this month"), then a monthly outlook list whose
  range column shows only with a range; a month's peek splits Recurring,
  Estimated, and One-time.
- **What If.** Strip: baseline, scenario, difference, in whole euros like
  Forecast. Scenario chart, impact table (its first month column also holds
  the rest of this month: "Dec–Jan"), and an Adjustments card with an Add
  menu, a 340px column beside the others that moves below them when the page
  is under 1100px wide; on mobile it sits between the chart and the impact
  table. The adjustments last for the browser tab.
- **Insights.** One view. View row: the period control, a Spread durables toggle that counts each durable's cost per day of its life, and Filter; on mobile the toggle is a switch in Filter. Then a strip (Income, Spent with its average per full month, Saved with its share of income,
  Recurring with its share of spending), then Income and expenses beside the
  Recurring split. The strip and Income and expenses follow the period and
  Filter; Income and expenses charts every month of the period from the first
  transaction on, naming each January by its year past 13 months; a single
  month leaves it to the strip. The other cards cover a rolling
  window and name it in their meta ("last 12 months"); Daily spending's lead
  notes "Without recurring". Then the month grid ("By month", with Expenses, Income, and Tags
  segments), Daily spending (the day calendar without recurring, beside
  average spending by weekday and the weekend share), and Budget history with
  a "Within" count of full months. No horizontal bar lists.
- **Portfolio.** The header holds the privacy toggle, Import, and Add booking
  ("Add" on mobile). With more than one depot or a paper one, the depot is
  chosen in the sidebar, or on mobile with a Depot pill in the view row (kept
  in the URL): All depots (every real depot), one depot, then the paper depots
  ("Ideas (paper)"), and Manage depots… at the end. It scopes every card. Strip: Value (its detail the unpriced note), Today (the holdings' day
  change with its percent, "today" or the price day's date), Unrealized gain
  (its return on the cost), and Gain of the range with its time-weighted
  return and window ("+5,0 % since 4 Dec 2025", "from 1 Mar 2026 to 3 Apr
  2026"); 1D leaves Gain out, since today's change is its whole range. On
  mobile the summary card leads with Value. Then Value beside Allocation,
  Holdings full width, Tags, then Period beside Returns (Returns alone on 1D).
  Period names its window as Gain does ("since 4 Dec 2025"; a custom window
  "1 Mar – 3 Apr 2026") and lists only what the strip lacks: opening value, net invested,
  the range's gain split into Price gain, Dividends (gross), Taxes, and Fees
  (paid, so negative; they add up to Gain, zeros included),
  money-weighted return ("a year" when annualized), and max drawdown with its
  dates ("−3,7 % from 6 Apr 2026 to 29 Sep 2026") and, with a comparison, the
  comparison's on a muted line ("MSCI World (EUNL) −8,2 %"); a past window names its
  unpriced holdings as text. Holdings counts the priced holdings. Holdings rows: security glyph (the company logo
  when there is one), name, depot ("2 depots" for several), shares, price
  (with its date before it when older than five weekdays), the day's change in
  percent, the holding's gain over the range under the range's name ("1Y";
  none on 1D, where it is the day's change), unrealized gain, and value. The
  Unrealized head switches its column between percent and euros, and the Value
  head between the value and its share of the priced value (as in the
  Allocation legend), Share; both start on the first and are kept per
  browser. Mobile rows
  keep name, one change, and value, where the change is the day's when sorted
  by Day, the range's gain when sorted by the range, and the unrealized gain otherwise, and the column head
  says which. Securities without any price follow in an Unpriced band with
  dashes, the price column saying "Looking up" or "No symbol". While one depot
  is chosen, Holdings and the closed list leave out the depot column. Sort: Value,
  Day, the range ("1Y"), Unrealized (by the percent or euros it shows), Name; a row without the figure stays last
  either way. A row opens the holding. An Open/Closed control at the end of
  the Holdings header, after the sort, so it never moves (kept in the URL), switches to the securities sold off in
  every depot: name, depot, the last sale's date, and the realized gain ("–"
  once a sale took missing shares),
  newest sale first, without a sort; mobile rows keep name and gain. While a
  holding is unpriced, the Value figure's detail says so once ("Excludes 1
  unpriced holding"), as a link to the Unpriced band, and a value of only
  unpriced holdings reads "–". Today shows "–" without an earlier price, and
  the return "–" while nothing was invested in the range; where the scope's
  figures start later than the range, at a holdings file or a first booking,
  Gain names that day ("since 7 Aug 2026"). While entries a missing booking
  would explain exist in the scope, the end of the view row (a row of its own
  on mobile) counts them ("4 missing bookings") with ghost Dismiss and Review
  buttons; Review opens Activity in that scope. The figures already follow the bank, so the row stays quiet; Dismiss
  hides it in this browser until a new gap appears, and Activity keeps listing
  every gap.
  Without bookings or holdings the page is one empty state: the import's drop
  target (tap to choose on mobile) beside Add booking, and the header has no
  privacy toggle, as there is nothing to hide.
- **Holding.** Breadcrumb Portfolio › name; ⋯ holds Add booking, Set price…,
  and Change symbol…. Opened for one depot on mobile, the view row holds that
  depot's pill, whose ✕ widens the page to all depots. Strip: Value (with the day's
  change and its percent, or "Price on 6 Nov" when the price is old), Unrealized gain (its return on the cost), Average cost (per
  share held, with the price), then Dividends (net, with the payment count)
  and Realized gain (with the sale count, or "Leaves out 1 sale with unknown
  cost" when a sale took missing shares) only once the depots shown have one;
  a position sold off leaves out Value and Unrealized gain while it has either.
  The phone's summary card leads with the first. Then the
  price chart, Lots at full width (its six columns don't fit half a laptop
  screen), then Bookings beside Security. Lots lists the three oldest open
  lots (acquired, depot, shares, cost, value, unrealized), then all of them on
  request; a lot from a holdings file reads Starting balance or Not in your
  history in place of its date. Then a Realized band of sales (sold, shares,
  proceeds, cost, gain, tax; cost and gain "–" when unknown); a sale opens its
  booking. Mobile lots keep acquired, value, and unrealized;
  mobile sales keep sold, proceeds, and gain (the cost is their difference).
  An unpriced holding shows Lots only when it has sales, and without a count. Bookings shows the latest
  three (date, type, shares × price, amount; a narrow card and phones put
  shares × price under the type) and links to the security's Activity. Security lists ISIN, Yahoo symbol with its lookup state
  and Change, kind, depots, shares held, its share of the priced value shown
  (as in the Allocation legend), and the latest own price with Remove
  (asked first; the price before it then shows). Warning rows above the
  strip: an unpriced holding's "No price for this security yet" with Set
  symbol and Set price, and a split Yahoo reports or another depot booked,
  held into by a depot that has not booked it, with Book split ("A 4:1 split
  on 24 Aug is not booked").
- **Portfolio activity.** The header holds search, Import (an icon on
  mobile), and Add booking ("Add" on mobile). View row: Period, Type, and
  Security pills, with Depot on mobile only, kept in the URL. One ledger list of bookings with month
  bands carrying the month's net; a row shows the security (or the depot for a
  fee or tax without one), the day, the booking's type, shares × price, depot,
  and the net amount, with a mark for imported rows. Paying out is ink without
  a sign, receiving is `income` with `+`, a split shows its ratio ("4:1"), and
  a transfer its shares. A row opens the booking dialog; the context menu holds
  Edit and Delete. Pages hold about 100 rows and break only between months. A
  paper depot's bookings are listed but leave the month's net unless the list
  is filtered to that depot. The ledger's own entries sit among the bookings
  where the ledger puts them and cannot be edited: a holdings file as
  "Holdings from the bank file" (its security count and depot) at the top of
  its day, followed by what it explains, and missing shares right below their
  sale. They read Starting balance, Not in your history, No longer at the bank,
  and Shares missing before this sale, with their shares as the amount, and
  open the security in that depot. A holdings file opens its positions
  (security, shares, cost) with Remove at the footer's start, also in its
  context menu, asked first since later sales may then miss shares. Above the
  list, on the first page, Missing bookings lists each entry but starting
  balances, oldest first, three before All N in its header (one on the
  phone), as warning rows that say what
  happened ("Sold 6 more shares than booked on 21 Oct 2026") with Add the
  purchase (Shares transferred in) or Add the sale (Sell), opening Add booking
  with the depot, date, security, and shares filled in; extra shares in a depot
  that has not booked a split say so and offer Book the split instead. It
  follows the chosen depot and the Security pill. Without bookings or holdings files, the empty state
  offers Import statements and Add booking.
- **Booking dialog.** The type first, then only the fields that type holds.
  The net amount follows gross, fee and tax until the broker's figure is typed,
  as Gross follows shares × price; it carries no sign, and the type signs it. A
  buy or sell starts its price at the security's stored close or own price on
  that day until a price is typed. With nothing booked yet, the security is an
  ISIN field; afterwards a Security select lists the booked securities, No
  security (for a fee or tax only; for other types the empty choice is blank),
  and Other ISIN…. A Split is titled Book split. A refund is a negative
  tax; a tax booking has no net field, since it moves exactly its tax, and
  states the direction below the fields ("Tax paid 25,00 €", "Tax refund
  +25,00 €"). Activity filtered to one active depot starts new bookings and
  imports in it. Delete sits at the footer's start.
- **Portfolio import.** Import in the header of the overview and Activity
  opens it; files dragged over any portfolio page show "Drop to import" over
  the page and open it with their preview, in the depot the page is filtered
  to. Drop or choose Consorsbank's holdings file
  (Depotübersicht CSV), Consorsbank or ING statements (PDF), any number of ZIP
  archives of them, or one CSV file of bookings on its own; CSV template at the footer's
  start downloads the bookings CSV's columns with one example per type. The
  dialog is wide and starts with the drop target alone; while the files are
  read, it names them with "Reading the files and looking up their
  securities…" in place of the drop target, and Cancel still closes it, since
  reading stores nothing. The
  preview starts with the Depot: the depot whose number the files name, else
  the only real depot without a number that holds no other bank's imports and
  names no other bank (it then keeps the number), else New depot with a Name
  field holding the bank's name; without a number, the depot Activity is
  filtered to, or the likely one. Changing the Depot previews again; a new
  depot is created by the import, never by the preview. Then it lists the
  depot number by its last digits ("…6789"), the files, their dates, and the
  already imported and already booked counts as separate properties;
  documents of another depot as one line per depot; skipped files with their
  reasons (the first five, then Show more); documents without bookings
  (account statements, reports) as one muted count; what the ledger will
  derive, new entries only, as one line per kind ("2 holdings differ from your
  bookings", "1 booking has missing shares" in body text, "9 securities start
  from the holdings file" muted), shown only once every holdings row has an
  ISIN; then "Holdings on 24 Nov 2026" with column labels (Security, ISIN,
  Shares, Cost; no ISIN on the phone) over each position's name in the file
  (wrapped, never cut), its ISIN (and the name found for it when that
  differs), shares and cost. A
  WKN without a known ISIN gets an ISIN field, never a guess; above the list,
  "Consorsbank didn't answer for 2 securities" with Try again, or "Consorsbank
  doesn't know 1 WKN" asking for its ISIN. A holdings file the depot already
  has reads "These holdings were imported before". A New band with the count
  of new bookings follows, then the first three with "N more bookings", before
  "Import holdings and 12 bookings"; when nothing is new, the primary button is
  Choose other files, as after errors. Rows
  that repeat a booking the depot holds from another source (such as one
  entered by hand) follow in full under an Already booked band; the import
  skips them. An empty Portfolio page carries the same drop target, which
  opens the dialog on the dropped files. When the first preview leaves nothing
  to decide (no errors, no other depot's documents, every holding's ISIN
  found, the depot certain: the one holding the files' number, or a new one
  where no depot could take it), the files are imported at once ("Importing…")
  without showing the preview, or, when nothing in them is new, the dialog
  says "Everything in these files was imported before." with Done. Every
  import ends on what it did: "Imported
  holdings and 24 bookings, skipped 3 files" with a check, the Depot ("Name
  (new)" when the import created it), Files, Dates, the skipped files with
  their reasons, and what the ledger will derive; Undo removes what the import
  stored (and a depot it created), Done closes.
- **Dividends.** View row: a year stepper spanning this year and every year
  with a dividend, fee, or tax, and on mobile the Depot pill; the chosen depot
  scopes the page. Strip, about dividends only: Dividends (net,
  against the same days a year earlier, or "vs 2025" for a whole year), Gross
  dividends of the year with the tax taken from them, and "Next 12 months,
  estimate" (before tax, from today whatever year is shown); the year's other
  taxes and fees are on Year summary. Then columns by security (the
  seven largest named, Other on top) with a Month/Year control, Dividend
  income, and Payments in month bands. On mobile payment rows keep the
  security and amount. Dividend income covers
  the 12 months through today (its meta names the window) and lists each
  security still held that paid in it: "Last 12 months, gross", "Next 12
  months, estimate" (the window's gross per share × the shares held now),
  Yield on the current value ("–" without a current price), and
  Yield on cost, both following the estimate. A row for securities no longer held keeps the total exact; the
  total row is before tax. Mobile rows keep the security and the estimate.
- **Year summary.** A calendar year of the real depots, never a paper one;
  it is not a tax report, so it names no tax pots. Header: privacy toggle and
  ⋯ with Export bookings CSV and Export closed positions CSV. View row: a year
  stepper and, when there is a depot to choose, "All real depots", since the
  chosen one does not apply here. Strip: Gain (the year's row of Returns, with its time-weighted
  return, "so far" while the year runs), Realized gain (sale count, or "Leaves
  out 2 sales with unknown cost"; "–" when no sale has a known cost),
  Dividends (net, with their tax), Taxes. Then Value: Opening value, Net
  invested, and Closing value, its meta naming the days ("1 Jan – 8 Dec
  2026"); with Gain, taken from the same series, they add up. Then By kind (sales, realized gain,
  gross and net dividends per instrument kind), Closed positions: securities
  the real depots sold out of that year, with held dates and, over the whole
  time held (the meta says so, since earlier years' sales count too),
  realized gain, net dividends, Tax on sales, and Result (gain plus dividends
  minus taxes), a row opening the holding; then Taxes beside Fees as property
  lists whose lines add up to their Total (tax lines are signed, a refund
  negative; the Vorabpauschale booked in January is named for the year before,
  "Vorabpauschale for 2025"; fees on trades are already inside the realized
  gain). Mobile rows keep the name and the last figure.
- **Holding tag and notes.** The Security card ends its properties with Tag
  (one per security, picked or created in place); Notes follow the
  properties.
- **Tags on Portfolio.** After Holdings, when any tag exists: each tag's
  value, share, target, and deviation (the share less the target, in
  percentage points, "−5,0 pp"), untagged holdings as No tag; mobile rows keep tag,
  share, and deviation. A chevron at a row's start opens its holdings (name and
  value), each opening the holding. The header holds the Invest label, an amount field,
  and Targets (a dialog of one percent field per tag, at most 100 %
  together). With an amount, a Next column shows where it goes: the largest
  shortfalls first, never past a target, and Without a target for the rest.
- **Recurring.** Views: Commitments (strip, Expenses and Income bands) and Audit
  (annual totals, Annual mix donut, true-cost list). The peek holds the
  schedule, Cost, Upcoming (the next dates as one line), and Posted (the
  latest three, then All N). Its full view puts the name, amount, Cost,
  Upcoming, and every posted transaction in the main column and the
  properties under Settings on the right; mobile keeps the peek's order.
  Posted rows show the date and amount, and the transaction's title only
  when it differs from the rule's.
- **Tags.** Rows: tag, archive date, flags for auto-add now or later
  ("Auto-add until 12 Dec") and budget exclusion, uses, and the tag's expenses
  in the selected period (the figure its detail view shows), with income as a
  smaller `+` figure before it when present. Bands show counts only: tags overlap, so their amounts never add up
  to a total. Sort: Spent, Usage, Name, Date created (oldest first by
  default, for a chronological list). The peek shows the created date. Mobile
  rows show tag, marker, and expenses.
- **Reports.** Generate PDF in the header. One form card at page width; on
  desktop its groups sit in two columns (options left; Sections and Scope
  right; Notes across), so the header action sits above content. Below 720px
  the groups stack in that source order. Every choice applies at once,
  including the date range once both dates make one. A missing choice shows
  under its group after Generate; a generated file is a row under Notes, and
  a server error is a toast. On mobile each option keeps its label left and its
  control right, and Sections list one per row.
- **Uncategorized.** Category suggestions come only from local automatic
  categorization and appear only while it is on; there are no LLM suggestions.
  Columns: Title, Date, Suggestion (a category pill that opens the picker),
  Confidence (right-aligned percentage), accept and reject, Amount. Rows without
  a prediction, such as income, show a Category pill and no confidence. With
  automatic categorization off, every row shows the Category pill. There is no
  "accept all": every suggestion here fell below the user's own confidence
  threshold. On mobile a row shows the suggested category's glyph, title,
  confidence, and amount; the peek shows "72 % confidence" with Accept and
  Reject.
- **Reconcile.** Checks imported statement rows one by one against tracked
  transactions. It never compares totals or balances: a statement covers one
  account, while the app may track several cards and cash. It lists bank rows
  only, never transactions missing from the statement. View row: To review
  with its count, Resolved, an account filter, and the last import on the
  right. To review bands: Suggested match (one candidate; Match on the row,
  Match all in the band), Several matches (Choose opens the peek; nothing is
  preselected), and No match (Create… opens the create dialog filled from the
  row, ending in "Create and match"). Every row has an Ignore menu of reasons:
  Cash withdrawal, Transfer between my accounts, Not something I track, Other
  reason… (free text). ⋯ in the header holds "Ignore remaining rows…", which
  confirms and then ignores every row to review in the account filter, on
  every page. The peek shows Booked, Account, Purpose (only a real one), the
  candidates as radio rows, and a search over all transactions; picking one
  with another amount adds a switch, on by default, to set it to the bank
  amount. The peek footer is always Match, Create…, then Ignore; only the ink
  fill moves (Match when candidates exist, Create… otherwise). Resolved lists
  matched, created, and ignored rows newest first with an outcome filter, each
  with its outcome icon (tooltip "Matched", "Created", or "Ignored"); its peek
  shows the outcome, the linked transaction or the reason, and Reopen. Reopening a
  created row asks whether to keep the transaction or move it to Trash. Every
  action shows an Undo toast; undoing a create moves the transaction to Trash.
  Import: choose an existing account (or add one) and drop a Commerzbank CSV;
  a preview shows rows, date range, new and already-imported counts, and the
  first rows before "Import 124 rows". An invalid row is named and nothing is
  imported. On mobile, row actions live in the peek; Match all stays in the
  band. A suggested match there stacks the bank row above the transaction, both
  in the same weight and joined by a short line, with the shared amount once;
  the card terminal's place ("//BERLIN/DE") drops from the bank row's name.
- **Settings and Admin** share one shell: a section list (Account, Appearance,
  Modules; Data: Categorization, Assistant, Balance snapshots, Depots, Import
  and export; Server: Health, Maintenance, AI, AI usage, Logs, System) and one
  section at a time. Sections of a module that is off hide. On desktop the section list stands beside
  the rail; on mobile Settings opens as a list of the sections, grouped the same way,
  with a section's current value at the right end where one value sums it up; each
  section is its own page with a Settings breadcrumb. Settings save on change; there
  is no Save button. Server sections need the admin password, shown as a
  single locked card. Health shows current readings, without history. Balance
  snapshots record a known balance at a moment;
  they are not reconciliation and never use that word. Add snapshot sits in
  the header. A section's cards never repeat the section's name as a title.
- **Modules, Depots, Phone tab bar.** Modules is two switches; the last one
  on is disabled. Switching Portfolio on shows a toast with Open. Depots lists each depot with its institution, "Paper" for a
  paper one, archived ones last, and Add depot in the header; a row
  opens its dialog (name, institution, a Paper depot switch), whose footer holds
  Archive or Restore and Delete. Phone tab bar sits in Appearance: four
  pickers, Tab 1 to Tab 4, where the first is required, a later one opens once
  the one before is set, and picking a page that another tab holds swaps them.
  Reset returns to the default once the tabs are chosen by hand.
- **Categorization settings.** A switch row, then the training status on its
  own row (Active with the training time, Training, Not enough history with
  its requirement, or Training failed in `over` with the fallback model's
  date), then Minimum confidence as a percentage field.
- **Assistant.** One conversation column with 14px answers. The composer is
  the only input in a bottom-fixed position; on mobile the tab bar hides while
  it has focus. It is a `sheet` with the `edge` ring rather than a field
  boundary. The caret alone marks its text focus, except in forced colors; its
  buttons keep the focus ring. The conversation keeps its insets. The header
  holds Recent chats and New chat, and the URL names the open chat. Reasoning, progress
  notes, and ledger reads share one activity line: while the Assistant works
  it names the current step, and once the answer starts it folds into a
  summary ("Reviewed 3 ledger views") that opens to list each step. A new chat
  lists recent chats instead of suggested questions. A proposed change is a
  card in the answer: a bold title that starts with its verb, the affected
  rows with glyph, date, and amount, then Dismiss and that verb in ink (Add,
  Update, Allocate), destructive ones included, since the title names what
  changes. Once decided, the buttons give way to the outcome and the answer
  continues below the card. A transaction the answer names is an underlined
  link that opens it in a peek beside the conversation; the URL names it.
  Selecting text in a finished answer shows Reply at the selection. Each Reply
  adds the passage to the composer as a quote with its own text field below; an
  earlier field left empty hides until its quote is clicked. ✕, or Backspace at the start of
  a field, removes the quote and keeps the text. Quotes clamp to two lines.
  A selection that holds a hidden amount can't be quoted.
- **Sign in, setup, 404.** Bare pages: a centered sheet with the app name, the
  fields, and one ink button. No marketing copy. An empty field shows its own
  error under it ("Enter your password."), never the browser's bubble.
- **404.** The app name, then a monochrome spending calendar in the Insights
  day-calendar style (17 weeks, month and weekday labels, a Less/More legend,
  an outlined today) whose darkest days spell 404, with only faint days around
  the digits so they stay legible. Below it: "This page does not exist", the
  requested path, and Go to dashboard. The calendar is decorative
  and hidden from assistive technology. Under reduced motion the cells only
  fade in.
- **Can't reach the server.** When a page fails to load because the server does
  not answer (a network failure, or a proxy's 502 or 504; never an error the app
  returns), its error state is a receipt printing from a slot: the app name, the
  time, NO ANSWER, Trying again, and one dot per retry (2s, doubling to 30s).
  Below it: "Can't reach the server", "The page loads by itself when it
  answers.", and Retry now. When the server answers, the receipt prints BACK
  ONLINE with the time and tears off, and the page loads again. The receipt is
  decorative and hidden from assistive technology; its paper shadow and
  uppercase receipt type belong to it alone.

## Copy

Allowed text beyond labels and data:

- Icon tooltips.
- One-line consequence warnings before destructive or irreversible actions.
- One-line empty states that end in an action.
- Definitions of Glossary terms, one or two sentences from `ui/src/app/terms.ts`, in a
  popover opened from the term's label (`Term`: a dotted underline; hover, tap, or Enter
  opens it). Only on metric, property, legend, and field labels, never on card or sheet
  titles and never on every occurrence; only for terms a non-expert cannot read correctly
  from the word (Unrealized gain, Gain, Net invested, Time-weighted return, Max drawdown,
  Paper depot), never for plain words (Value, Today, Taxes, Fees,
  Dividends, Kind, Shares, Price).

**No inline explanation.** An explanation says what something means, why it is
so, or what to do about it. It lives only in a `Term` popover, defined once in
`terms.ts`; the screen holds names, data, states, and actions. So:

- Don't restate a definition a `Term` on the screen gives, or a fact the screen
  already states.
- Don't narrate a control: changing it never adds or swaps in copy that explains
  the new state.
- Don't append a reason to a label, status, or detail ("Oldest first, for the
  running balance", "is not booked, so shares and gains do not match").
- Don't instruct when the screen already holds the action ("Add order
  statements any time").

The free-text slots, a dialog's `warning`, a metric's `detail`, an `EmptyState`,
and a field's `hint`, carry only the kinds listed above. When something needs
explaining, give its label a `Term`; otherwise it goes unexplained.

Everything else is banned: subtitles, eyebrows, field helper text, button
sublines, menu-item descriptions, page intros, and "Learn more" prose. Titles are
plain nouns ("Budgets", not "Your budgets at a glance"). Placeholders are a field
name or a real example, never an instruction.

One label says one thing. Don't join two facts with "·", or with a comma or
slash standing in for it. Give the second fact its own place (a property, a
column, a row flag icon, or a muted line), connect the parts with real words
("from", "in", "on"), or drop it when the screen already shows it.
Restructuring a label must not add words that weren't there.

Tooltips go only on icons. Their text equals the icon's accessible name, and
what they say is also on the peek or detail screen, or is a nice-to-have.
Facts you scan a list for stay as text.

## Glossary

One name per figure, on every page and on iOS.

| Use | Never |
| --- | --- |
| Income | Cash in |
| Likely: the forecast's central projection | Expected |
| Recurring only: the forecast line from recurring rules alone | |
| Today: the current day in charts and controls | Now |
| Projected: a budget's month total if the month's spending goes on at its daily rate so far, with the month's recurring charges in full | Likely, Expected |
| On pace, Over pace: a budget's only states, while its month runs. Over pace once the projected total is more than 10 % above the budget | Under pace, At risk, Behind |
| vs and the window compared, from `comparison_period`: "vs 1–2 Nov", "vs Nov", "vs 3–9 Nov 2025" | vs previous, vs last period |
| In progress: the month not yet over, in legends; tooltips add "so far" | Partial |
| Other: the categories a chart folds together | |
| Invested: money paid in minus money paid out since the first booking | Deposits, Contributions |
| Unrealized gain: value minus the first-in-first-out cost of the shares held | Paper gain, Open P/L |
| Realized gain: a sale's proceeds minus the cost of the shares sold. A sale that took missing shares has an unknown cost and shows "–"; totals leave it out and say how many they leave out | Profit |
| Starting balance: shares a bank's holdings file shows for a security the depot never booked before, at the file's cost and held from January of the file's year; returns before the file are unknown | Opening position |
| Gain: the change in value over a range, net of money paid in or out, with its time-weighted return after taxes and fees. That return counts a buy from the start of its day and sales, dividends, fees and taxes at its end; a range that never held priced shares has none. A position sold before it had any price adds only its cash result to gain | Performance, P/L |
| Unpriced: a held security without any price, left out of every total | Missing |
| Depot: an account that holds securities | Broker account, Portfolio |
| Paper depot: a depot to mirror another depot or try ideas. It counts only when chosen on its own, never in All depots, net worth or the year's figures | Virtual depot, Musterdepot, Demo depot |
| Shares transferred in, Shares transferred out: shares moved between depots or brokers at their carried cost | Transfer in, Transfer out |
| Max drawdown: the deepest fall of the time-weighted return from an earlier high within the range | Max loss |
| Today: the holdings' change since the previous close, named "today" or by the price day | Day change |
| Net invested: money paid in minus money paid out within a range | Money added |
| Time-weighted return: the return of the holdings, whenever money was paid in; after taxes and fees | TTWROR |
| Money-weighted return: the rate the user's own money earned, counting when it was paid in and out | IRR |
| Comparison: a security's price change over the same range, beside the time-weighted return; an accumulating ETF's price includes its dividends, and the portfolio's return is after taxes and fees | Benchmark index |

A period in progress compares with as many days at the start of the previous
period. The Digest names its window the same way.

## Motion

Motion is functional. If an action happens many times a day, it does not animate.
The 404 calendar and the can't-reach-the-server receipt are the only
decorative exceptions.

| Element | Motion |
| --- | --- |
| Hover, list navigation, page navigation, drill-in | None |
| Sidebar to rail and back | The selected row closes to its icon in 200ms; what leaves fades out 8px to its side in 80ms, and what arrives fades in from there in 160ms, 20ms later, as one block. Icons and the page stay still |
| Menus and popovers | 150–180ms opacity and scale from 0.97, from the trigger, `cubic-bezier(0.23, 1, 0.32, 1)`; exit faster than enter |
| Tooltips | Delay the first one; later ones open instantly |
| Dialogs, receipt viewer | 180ms opacity and scale from 0.97 with the scrim, `cubic-bezier(0.23, 1, 0.32, 1)`; exit 120ms |
| Toast | Rises 8px in 220ms; a message that replaces another fades in (150ms); leaves without motion |
| Peek, mobile bulk bar | None; the peek opens many times a day, and the mobile bulk bar swaps with the tab bar |
| Sheets, desktop bulk bar | 200–260ms (bulk bar 220ms), `cubic-bezier(0.32, 0.72, 0, 1)`; sheets dismiss on a flick and can be caught mid-motion |
| Charts | Hover dimming 120ms; nothing on load or range change |
| Press | `scale(0.98)` in 120ms, with the hover tone on touch too |
| Switch thumb, sidebar caret | 120ms |
| Reordered rows | The neighbours move aside in 200ms; the dropped row stays where it lands |
| Slow save or period change | After 150ms, what waits fades to half strength in 150ms |
| 404 calendar | Cells fill in week by week once (about 2s, opacity and scale from 0.3); a few light cells then fade in and out slowly |
| Server receipt | Feeds up from the slot in line steps once (about 1.3s); each dot fades and scales in; on an answer, feeds out, tears off with a slight tilt, and fades |
| Assistant | The Reply button fades in (150ms). A sent question rises 6px into place (200ms); streamed answer words fade in (240ms); the activity label rises 6px in (220ms) as the old one leaves upward (150ms); while the Assistant works, a highlight sweeps the label (1.8s, linear); the step list and a reasoning summary fade in as they open (200ms) while the caret turns (160ms), and steps that arrive while the list is open rise in; send and stop cross-fade and scale (160ms); the scroll-to-latest button fades in (150ms); a change card rises 6px and settles from 98.5% scale (260ms), its outcome fades in, and a dismissed or failed card's rows dim (200ms). Opened chats appear without motion |

A closing menu, sheet, or dialog takes no more presses and passes none to the
page behind it.

Animate only `transform` and `opacity`; the Assistant's working highlight moves
its background instead. Under reduced motion, keep opacity changes and drop
movement; the working highlight becomes a slow fade.

## Mobile

- Bottom tabs: up to four pages, then More. By default Dashboard,
  Transactions, Budgets, and Insights, or Portfolio, Activity, and Dividends
  with the portfolio alone. Each user picks the tabs in Settings › Appearance;
  the choice is stored on the server. When switching Expenses off leaves a
  choice without Portfolio, Portfolio leads what is left. More opens a navigation sheet with every
  other page in two columns, one titled block per sidebar group, with Portfolio
  as one entry; there, tapping the page's title opens a sheet with its four pages. Sign out is in
  Settings › Account only.
- Menus, filters, and dialogs become bottom sheets. A filter sheet is titled
  Filter, with Clear beside the title while a filter is set.
- The round + floats over the list, whose end scrolls clear of it. It hides with
  the tab bar.
- Paired short fields (type and date, shares and price) share a line in the
  booking sheet. The receipt viewer's zoom and download sit in a bar below the
  receipt.
- One bottom-anchored layer at a time. The tab bar hides while the bulk bar or a
  sheet is showing, and while an input has focus or the keyboard is open.
- Sheets anchor to the bottom edge and pad for the safe area.
- No inputs in bottom-fixed bars. Search lives at the top.
- Desktop and mobile keep the same capabilities.

## Accessibility and State

- Text meets 4.5:1; component boundaries and meaningful graphics meet 3:1.
- Keep focus visible and restore it after dialogs, sheets, and popovers close.
- Support the keyboard, screen readers, reduced motion, increased contrast, and
  forced colors. Beyond standard browser behavior and Esc: `↑`/`↓` move through
  list rows, `Enter` opens the peek, `F6` switches focus between list and peek,
  `/` focuses search, Shift-click selects a range, and `⌘Z`/`Ctrl+Z` triggers
  the Undo of a visible toast.
- Hit targets are at least 24 by 24px on desktop and 44 by 44px on touch. A
  compact control may use a larger hit area. Hit areas never overlap.
- Rings and outlines are never clipped: a scroller or clipping box pads by at
  least the ring's width.
- Content revealed on hover is always visible on touch: hide it only inside
  `(hover: hover) and (pointer: fine)`.
- Keep content in the viewport at supported widths and at 200% zoom.
- Keep loading, empty, failed, unavailable, disabled, selected, and destructive
  states distinct.
- Preserve entered data after failed mutations and show readable server errors.
- Use the shared confirmation dialog for destructive actions, never native
  browser prompts.

## Review checklist

Use the relevant checks in the states, layouts, and themes the change affects.
Can someone find the next action and keep their place as the view updates?

1. Every amount is whole, untruncated, and formatted by `format.ts`.
2. Signs touch their figures; percents carry a no-break space.
3. Each figure uses its Glossary name, and a comparison names its window.
4. Type sizes, weights, and icon sizes come from the tokens.
5. Every control reaches its hit target, and no two hit areas overlap.
6. Icon-only buttons centre their glyph and have a name and a tooltip.
7. Focus rings and outlines show in full, including at a scroller's edge.
8. Nothing that hover reveals is missing on touch.
9. Charts name at most seven categories, mark the month in progress, and keep
   exact values in the table.
10. No inline explanation: copy names, shows, or warns, and never restates,
    narrates, justifies, or instructs.
11. No label joins two facts with "·", and only icons carry tooltips.

`uv run ui-shots --routes Dashboard` captures one page in both layouts and
themes. Omit `--routes` for all pages.

## Enforcement

**Closed primitive kit.** Pages compose these primitives from
`ui/src/components/ui/` and nothing else visual: `AppFrame`, `Panel`, `Sheet`,
`ChartCard` with the charts `LineChart`, `ColumnChart`, `StackedBands`, `Donut`,
`BudgetBar`, and `WeekdayBars` and the grids `MonthGrid`, `BudgetGrid`, and
`DayCalendar`, `LedgerRow` with its column-head `HeadToggle` and its mobile `PairRow` and `RowNote`, `DayBand`, `MetricStrip` with its mobile `SummaryCard`, `ViewRow`, `PeriodControl`,
`MonthPicker`, `Menu` with its right-click `ContextMenu`, `Popover` with its `Term` and `PopoverChoices`, `Tooltip`, `Dialog`, `EntryDialog`,
`BottomSheet`, `BulkBar`, `Peek` with its `PeekLayout` and `AsideLayout`,
`PropertyList`, `SettingsShell`, `Notes`, `ReceiptSection`, `ReceiptViewer`,
`LocationMap`, `PrintLedger`, `Amount` with its `AmountRange`, `Gain`, and `PercentChange`,
`CategoryGlyph` with its `InstrumentGlyph`, `SuggestionBox`, the Assistant's `ChatThread`, `ChatTurn`,
`ChatBubble`, `ChatMarkdown`, `ChatActivity`, `ChatActions`, `ChatRecent`,
`ChatRecentMenu`, `ChatApproval`, and `ChatComposer`, and the controls `Button` with its in-page `JumpLink`, `IconButton`, `SegmentedControl`,
`Switch` with its `SwitchField`, `Checkbox`, `Radio` with its category `PaletteRadio`, `Pill`, `TagChip`, `SortMenu`, `TextField` with its `FieldPair`,
`Field`, `Combobox`, `EmptyState`, `Status`, and `Toast`. Confirmations are a
`Dialog` variant; loading and failed pages are `Panel` variants, and a failed page
shows `ServerReceipt` while the server does not answer. A visual difference is a variant on the
primitive, never a page-local class. A new primitive requires a
change to this document.

**Lint.** oxlint replaces ESLint. Rule messages say what to do instead.

- `no-restricted-imports`: `radix-ui` and `@radix-ui/*` only inside
  `src/components/ui/`.
- `react/forbid-dom-props` and `react/forbid-component-props`: outside
  `src/components/ui/`, no `className` or `style`, and no `subtitle`,
  `eyebrow`, `description`, or `caption` props.
- Local rule `design/no-raw-visual-classes` (`ui/lint/design.js`): classes come
  from the kit's CSS module, so a literal class name is an error everywhere,
  except Tailwind's `sr-only`. Tailwind supplies only the CSS reset.
- Local rule `design/icon-size`: a Phosphor icon's `size` is an `ICON_SIZE`
  constant.
- Local rule `design/no-dot-separator`: no "·" in strings, templates, or JSX
  text outside the tests, browser titles included. The `ast-grep` rule
  `no-dot-separator` holds server strings the apps show, such as Assistant
  card details and PDF text, to the same rule.
- Local rule `design/no-hand-formatted-numbers`, in `src/pages/` and
  `src/app/` outside `format.ts`: no `toFixed`, no percent or sign built in a
  template, concatenation, or JSX text.
- `no-restricted-globals` and `no-restricted-properties`: no native `alert`,
  `confirm`, or `prompt`.
- Local rule `design/no-product-effect`: `useEffect`, `useLayoutEffect`, and
  `useInsertionEffect` only inside `src/components/ui/`. Product code loads data
  with `useQuery`, computes in render, works in event handlers, or uses a kit
  hook from `src/components/ui/hooks.ts`.
- Local rule `design/no-comments`: no comments; a name, type, lint message, or
  test carries the knowledge. Tool directives such as `oxlint-disable -- reason` stay.
- Keep `react/exhaustive-deps`, `rules-of-hooks`, `only-export-components`, and
  the TypeScript rules. Warnings fail the lint run.

**CSS check.** `ui/lint/css.js` runs with `npm run lint` and rejects, in every
stylesheet under `ui/src/`: a font size that is not a `--text-*` or
`--print-text-*` token; a weight other than 400, 500, or 600; a weight change
on a selected, current, pressed, or checked selector; `:hover` outside
`@media (hover: hover)`; content hidden at rest that only hover reveals;
`transition: all`; `ease-in`; `scale(0)`; a transition or keyframe that
animates anything but `transform` and `opacity` (the Assistant's `shimmer`
excepted); a blurred `box-shadow` outside `var(--float-shadow)`;
`backdrop-filter`; a gradient outside a `mask` or the Assistant's `.working`
highlight; remote `url()` or `@import`; and any comment.

**Layout checks.** The desktop route theme audit and the mobile surface
contracts measure every canonical surface: no truncated element holds an
amount, icon-only buttons centre their glyph within 0.5px, every control
reaches 24px on desktop and 44px on mobile, no two hit areas overlap, and no
row fill paints a square corner inside a rounded surface
(`ui/tests/layout-invariants.ts`).

**Visual snapshots.** Playwright baselines cover the dashboard, transactions
with peek, add dialog, and budgets in light and dark at desktop and mobile
widths. Update a baseline only for an intentional change, after inspecting the
diff.

## Banned

- Shadows on in-flow surfaces; borders around groups; row dividers; nested cards.
- Colored buttons, colored selection, and any hue in chrome outside `focus`.
- Gradients (except the Assistant's working highlight), glow, glass, and
  decorative blur.
- Monospace numbers, uppercase kickers, eyebrows, subtitles, helper text, and
  page intros.
- Labels that join two facts with "·", and tooltips on text.
- Red expenses and minus signs on expenses.
- Per-row action buttons outside triage queues, and a global create button.
- `transition: all`, `ease-in`, `scale(0)`, staggered entrances, load
  animations (except the 404 calendar and the server receipt), and animated
  layout properties.
- Two bottom-anchored layers at once; inputs in bottom-fixed bars other than
  the Assistant composer.
- Native `alert`, `confirm`, and `prompt`.
- Remote fonts, icons, or other visual assets in the app.
