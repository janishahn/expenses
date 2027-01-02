# Expenses iOS Design

This document defines the stable native design rules for the SwiftUI app. It does
not record current screen contents or feature-specific behavior. Use the code,
API contracts, and tests for those facts.

## Native Structure

- Preserve product capability, not the web route or component structure.
- Use native navigation, lists, forms, sheets, dialogs, search, previews, and
  sharing where they fit the task.
- Keep frequent destinations easy to reach and group lower-frequency work in a
  clear secondary area.
- Use focused screens or sheets for detail and edit work instead of copying dense
  desktop layouts.
- Keep finance data compact, legible, and scannable.
- Tabs keep one toolbar order: period, filter or add, then More. Period menus are
  the shared `PeriodMenu`, or its month steps where a screen runs by month. The
  steps share one row at the top, ‹ Oct 2026 ›, and keep the menu open. Hide Amounts is the
  last item of every More menu.
- With Expenses on, Portfolio is one entry in More. Its four pages switch in place
  from the title menu, so they keep a small title on the left and Back leaves
  Portfolio in one step. A page with its own tab opens there. With the portfolio
  alone, the pages are tabs and More rows without a title menu.
- The chosen depot stays chosen on Overview, Activity, and Dividends, and the
  subtitle names it. Year Summary covers every real depot and says so. A list
  opened from another page keeps its own filter. Beside three toolbar buttons the
  subtitle truncates (`portfolioSubtitle`), or the system hides the buttons. Above
  the default text size, the Dividends depot menu moves into More for the same reason.
- Filters open the shared filter sheet titled Filter. Changes apply live; Clear
  keeps it open and Done closes it.
- The floating add button may cover a row at rest, but every list that shows it
  scrolls its last row clear of it. The room comes with the button's modifier;
  nothing else moves around it.
- A detail screen's head starts on the cards' edge, and the bar shows its title once
  the head scrolls away.

## Liquid Glass and Surfaces

- Use native Liquid Glass for navigation-adjacent controls, floating actions,
  modal surfaces, and selected summary surfaces.
- Do not wrap every list row or dense data surface in glass.
- Use interactive glass only for interactive elements.
- Prefer native material and animation APIs over custom blur stacks.
- Use semantic color, spacing, and type to carry hierarchy before adding effects.
- Keep colors, shadows, and materials in DesignSystem. Use native materials for
  floating surfaces such as chart tooltips, not borders and shadows.
- Dark cards sit a visible step above the page. Increase Contrast widens the step.

## Components and Data

- Build a small set of shared native styles for summaries, actions, states,
  formatting, chips, form rows, and error details.
- Use Swift Charts for native charts. Keep units, exact values, accessible labels,
  and a useful nonvisual reading of the data.
- A chart's scrub tooltip is the shared overlay, `chartTooltip(at:tip:)`, not a
  chart annotation.
- Mark the month in progress: tooltips say "so far", and the Dashboard spending
  bands and the Portfolio's monthly returns keep it inside one dashed outline
  with "In progress" in the legend, as the web does. Other Swift Charts need no
  outline. Keep the month out of averages and full-month comparisons.
- Use monospaced digits for amounts and other data that benefits from alignment.
- Write numbers as the web does: a true minus or a plus attached to the figure
  (−4,20 €, +3 050,00 €), and a percent with a no-break space (43 %). Expenses
  carry no sign. Format through `AppFormatters`, never ad hoc.
- Within a card, every figure shares one precision: cents where the card shows
  exact amounts, whole euros on budget screens and for projections.
- Use the web's words: Income, Likely for projections, Today for the current point,
  and On pace or Over pace for budgets. A comparison names its window from the
  API, such as "vs 1–2 Nov" or "vs Nov".
- A category's color is its stored palette slot. Rows that carry only a category id
  look it up in the category options. Charts and legends show the seven largest
  categories and fold the rest into one gray Other.
- Rows have one anatomy, `TrailingRow`: glyph, title, trailing value, and an
  optional line or bar below. The glyph and value sit on the title's first line;
  the title truncates at the value, and the value never truncates.
- Head and summary figures scale down to fit their place (`FittingAmount`) rather
  than truncate. In stacked rows, use `AmountText` with `fitsWidth` when a
  value can exceed the available line width.
- Actions inside a warning or notice row are small bordered capsule buttons.
- No inline explanation, as on the web: an explanation sits behind an
  `InfoButton` beside its label, with the web's definition from `Glossary`.
  Section footers, detail lines, and text that appears when a control changes
  never explain; a footer only warns before a destructive or broad change.
- The line below says one thing and means the same on every row of a list.
  Don't join facts with "·", or with a comma or slash standing in for it; give
  the second fact the trailing value, a glyph mark, a day section, or a row on
  the detail screen, or connect the parts with real words ("from", "on", "in").
  Restructuring must not add words that weren't there. iOS has no hover, so a
  fact that doesn't fit goes on the detail screen.
- Use Title Case for buttons, menu items, toggles in menus, alert buttons, and
  navigation titles. Use sentence case for section headers, form rows, body text,
  placeholders, empty-state titles, and descriptions.
- Take padding and stack spacing from the `Spacing` scale in `Theme.swift`
  (2, 4, 8, 12, 16, 20, 24). Snap a gap by its role; name an optical one-off by
  its reason.
- An inset that makes text as tall as a control is not a gap. Scale it with the
  control (`@ScaledMetric` on the same text style) instead of snapping it to a
  step; a fixed inset beside a scaled control misaligns at other text sizes.
- In a baseline-aligned row, a view without text, such as a bitmap, a shape, or a
  spinner, puts its bottom edge on the baseline. Center it on the line with
  `.centeredOnFirstLine(_:)`, never a fixed offset.
- Use text styles, never fixed font sizes, so text follows Dynamic Type.
- A Dashboard tag filter hides Budgets and the overall budget and narrows
  durable purchases, as on the web.
- Show an expense at its net after reimbursements, with the reimbursement mark
  before the amount. Mute reimbursement income and give it the same mark, since
  its expense already counts it. Keep the charged amount in the row's
  accessible label and on the detail screen.
- Use native camera, Photos, Files, Quick Look, and share-sheet flows. Show image
  receipts like photos (zoom from the preview, swipe down to close); Quick Look
  is for documents such as PDFs. Keep
  generated reports, exports, and backups owned by the server.
- Keep destructive actions explicit and confirm irreversible or broad changes.

## Interaction and Accessibility

- Support light mode, dark mode, Dynamic Type, VoiceOver, and Reduce Motion.
- Keep touch targets large enough without making dense information hard to scan.
- Keep loading, empty, failed, unavailable, disabled, and destructive states
  distinct.
- Use haptics only for committed actions and clear state changes, such as a save,
  a bulk edit, or a copy. Do not add them to navigation, scrolling, continuous
  updates, or changes of period, filter, sort, or segment. The one exception is scrubbing
  the Insights daily calendar (touch and hold, then drag): it ticks once per day
  passed, like a picker's detents, harder on days with more spending.
- Keep in-progress text readable without animation. Do not use fake percentages
  or motion as the only sign that work continues.
- Preserve user input after errors and show a readable error with a next action.

## Privacy and Security

- Conceal sensitive content when the app enters the background or app switcher.
- Respect the existing local-unlock and stored-session boundaries; local unlock
  does not replace backend login or admin elevation.
- Do not persist finance-domain data on device unless the product design changes
  that boundary explicitly.
- Keep one-time tokens and generated secrets selectable and copyable when first
  shown, and require confirmation before revocation.

## Avoid

- Recreating web navigation or desktop tables in SwiftUI.
- Decorative glass on every row.
- Custom controls when a clear native control already fits.
- Persisting transient progress or tool activity as settled content.
- Hiding an action behind a swipe gesture with no visible alternative.
- Joining facts with "·" in one Text (`ast-grep` rule `ios-no-dot-separator`).

## Review Checklist

Use the relevant checks for the change. For keyboard or gesture changes, try
interrupting the interaction in the simulator. Check that the draft, reading
position, and controls stay where the user expects.

- The last row of every list with the add button scrolls clear of it.
- No amount truncates; titles truncate at the value instead.
- Row glyphs and trailing values sit on the title's first line.
- Icons and buttons beside a text field or title center on its line at the
  smallest, default, and largest text sizes.
- Words follow the glossary, and numbers follow the number forms.
- No footer, detail line, or new text explains a label or a control's state.
- No "·" between facts; each row's line says one thing.
- Buttons, menu items, and titles use Title Case; headers and body use sentence case.
- Light and dark mode both read well, including card edges in dark mode.
- The screen still works at the largest accessibility text size. Check the
  rendered figures with ordinary and large amounts. Accessibility labels
  can stay intact when the screen clips a digit.
- `ast-grep scan` reports nothing.
