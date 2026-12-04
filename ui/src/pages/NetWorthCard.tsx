import { useQuery } from "@tanstack/react-query"
import { apiFetch } from "../app/api"
import type { PortfolioNetWorth } from "../app/api-types"
import { PORTFOLIO_KEY, unpricedText, useBookings } from "../app/portfolio"
import { Amount } from "../components/ui/Amount"
import { ChartCard, ChartTable, ChartTooltip } from "../components/ui/ChartCard"
import { LineChart } from "../components/ui/Charts"
import { useIsDesktop } from "../components/ui/layout-state"
import { MenuItem, MenuLink, MenuSeparator } from "../components/ui/Menu"
import { dayAxis, thinned } from "./portfolio-ranges"

const FULL_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })

const LINES = [
  { key: "total", label: "Net worth", color: "var(--ink)" },
  { key: "portfolio", label: "Portfolio", color: "var(--cat-1)" },
  { key: "balance", label: "Balance", color: "var(--cat-5)" },
] as const

// The bank balance plus the value of all depots (paper ones left out), from the first booking. On
// the Dashboard while both modules are on; hidden until there is a booking.
export function NetWorthCard({ onHide }: { onHide: () => void }) {
  const isDesktop = useIsDesktop()
  const netWorth = useQuery({
    queryKey: [...PORTFOLIO_KEY, "net-worth"],
    queryFn: () => apiFetch<PortfolioNetWorth>("/api/portfolio/net-worth"),
  })
  // Only whether there are any: before the first booking the card would show the balance alone.
  const bookings = useBookings({ limit: 1 })
  if (!bookings.data?.length || (netWorth.data && !netWorth.data.points.length)) return null
  const points = thinned(netWorth.data?.points ?? [])
  const axis = dayAxis(points.map((point) => point.date))
  const last = points[points.length - 1]
  // Holdings without any price count as nothing, so say they are missing.
  const unpriced = netWorth.data?.unpriced.length ?? 0
  const value = (key: (typeof LINES)[number]["key"], index: number) =>
    key === "total" ? points[index].total_cents : key === "portfolio" ? points[index].portfolio_cents : points[index].balance_cents
  // Today, a portfolio held only unpriced is unknown, not zero.
  const unknown = (key: (typeof LINES)[number]["key"], index: number) =>
    key === "portfolio" && unpriced > 0 && index === points.length - 1 && points[index].portfolio_cents === 0
  const lineValue = (key: (typeof LINES)[number]["key"], index: number) => (unknown(key, index) ? "–" : <Amount cents={value(key, index)} />)
  const dateLabel = (index: number) => FULL_DATE.format(new Date(`${points[index].date}T00:00:00Z`))
  return (
    <ChartCard
      title="Net worth"
      meta={last ? <><Amount cents={last.total_cents} decimals={false} /> today</> : undefined}
      lead={unpriced ? { note: unpricedText(unpriced) } : undefined}
      menu={
        <>
          <MenuLink to="/portfolio">Open in Portfolio</MenuLink>
          <MenuSeparator />
          <MenuItem onSelect={onHide}>Hide from dashboard</MenuItem>
        </>
      }
      legend={LINES.map((line) => ({ key: line.key, label: line.label, color: line.color, mark: "line" as const }))}
      empty={netWorth.isLoading ? "Loading…" : netWorth.isError ? "Net worth is unavailable" : undefined}
      table={
        <ChartTable
          label="Net worth"
          columns={["Date", ...LINES.map((line) => line.label)]}
          rows={points.map((_, index) => ({
            key: String(index),
            cells: [dateLabel(index), ...LINES.map((line) => lineValue(line.key, index))],
          }))}
        />
      }
    >
      {(focus) => (
        <LineChart
          labels={axis.labels}
          ticks={axis.ticks}
          height={isDesktop ? 180 : 140}
          focus={focus}
          series={LINES.map((line) => ({ key: line.key, values: points.map((_, index) => value(line.key, index)), color: line.color }))}
          tooltip={(index) => (
            <ChartTooltip
              title={dateLabel(index)}
              rows={LINES.map((line) => ({
                key: line.key,
                label: line.label,
                value: lineValue(line.key, index),
                color: line.color,
                mark: "line" as const,
              }))}
            />
          )}
        />
      )}
    </ChartCard>
  )
}
