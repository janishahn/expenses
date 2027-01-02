import { t } from "../../i18n/messages"
import { useId, useLayoutEffect, useMemo, useRef, type CSSProperties, type MouseEvent, type PointerEvent, type ReactNode } from "react"
import clsx from "clsx"
import { usePrivacy } from "../../app/privacy"
import { Swatch, type ChartFocus } from "./ChartCard"
import { TipOpen, useChartTip, useInlineSize, type PointerAt } from "./chart-pointer"
import { EmptyState } from "./EmptyState"
import s from "./kit.module.css"

const W = 600

function dimmed(focus: ChartFocus | undefined, key: string): boolean {
  return Boolean(focus?.key) && focus?.key !== key
}

function niceTicks(lo: number, hi: number, count: number): number[] {
  const raw = (hi - lo) / count
  const magnitude = 10 ** Math.floor(Math.log10(raw))
  const steps = [1, 2, 2.5, 5, 10].map((factor) => factor * magnitude).filter((value) => value <= raw * 2)
  const ticksFor = (step: number) => {
    const ticks: number[] = []
    for (let value = Math.ceil(lo / step) * step; value <= hi; value += step) ticks.push(value)
    return ticks
  }
  const preferred = steps.findIndex((value) => value >= raw)
  return (
    steps
      .slice(0, preferred < 0 ? steps.length : preferred + 1)
      .reverse()
      .map(ticksFor)
      .find((ticks) => ticks.length >= 2) ?? ticksFor(steps[0])
  )
}

function labelTicks(all: number[], hidden: boolean, formatY: (value: number) => string) {
  const kept: Array<{ tick: number; text: string }> = []
  for (const tick of all) {
    const text = formatY(tick)
    const last = kept.at(-1)
    if (last?.text !== text) kept.push({ tick, text })
    else if (Math.abs(tick) < Math.abs(last.tick)) last.tick = tick
  }
  return { ticks: kept.map((entry) => entry.tick), yLabels: kept.map((entry) => (hidden ? "••••" : entry.text)) }
}

function yAxisStyle(labels: string[]): CSSProperties {
  return { "--yw": `${Math.ceil(Math.max(0, ...labels.map((label) => label.length)) * 6.5)}px` } as CSSProperties
}

function runs(values: Array<number | null>): number[][] {
  const out: number[][] = []
  let run: number[] = []
  values.forEach((value, index) => {
    if (value === null) {
      if (run.length) out.push(run)
      run = []
    } else run.push(index)
  })
  if (run.length) out.push(run)
  return out
}

const SCREEN_INSET = 8

export function PointerTip({ at, open, children }: { at: PointerAt; open?: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const tip = ref.current
    if (!tip) return
    tip.style.marginLeft = ""
    const box = tip.getBoundingClientRect()
    const right = document.documentElement.clientWidth - SCREEN_INSET
    const shift = box.left < SCREEN_INSET ? SCREEN_INSET - box.left : box.right > right ? right - box.right : 0
    if (shift) tip.style.marginLeft = `${shift}px`
  })
  const dx = at.flip ? "calc(-100% - 14px)" : "14px"
  const dy = at.above ? "calc(-100% - 14px)" : "14px"
  return (
    <div
      ref={ref}
      className={s.pointerTip}
      style={{ left: at.x, top: at.y, transform: `translate(${dx}, ${dy})`, pointerEvents: open ? "auto" : undefined }}
    >
      <TipOpen.Provider value={open ?? null}>{children}</TipOpen.Provider>
    </div>
  )
}

let measureContext: CanvasRenderingContext2D | null | undefined

function textWidth(text: string, font: string): number {
  if (measureContext === undefined) measureContext = document.createElement("canvas").getContext("2d")
  if (!measureContext) return text.length * 7
  measureContext.font = font
  return measureContext.measureText(text).width
}

function axisFont(): string {
  const style = getComputedStyle(document.documentElement)
  return `${style.getPropertyValue("--text-12")} ${style.getPropertyValue("--font-ui")}`
}

function fittingLabels(candidates: number[], labels: string[], at: (index: number) => number, plotWidth: number, font: string) {
  const n = labels.length
  const box = (index: number): [number, number] => {
    const width = textWidth(labels[index], font)
    if (index === 0) return [0, width]
    if (index === n - 1) return [plotWidth - width, plotWidth]
    return [at(index) - width / 2, at(index) + width / 2]
  }
  const GAP = 8
  const last = candidates.includes(n - 1) ? box(n - 1) : null
  const shown = new Set<number>()
  let end = -Infinity
  for (const index of candidates) {
    const [left, right] = box(index)
    if (left < end + GAP || (index !== n - 1 && last && right + GAP > last[0])) continue
    shown.add(index)
    end = right
  }
  return shown
}

function spacedTicks(ticks: number[], plotWidth: number, n: number) {
  const gap = plotWidth > 0 && n > 1 ? (40 * (n - 1)) / plotWidth : 0
  const shown = new Set<number>()
  let last = -Infinity
  for (const tick of ticks) {
    if (tick - last >= gap) {
      shown.add(tick)
      last = tick
    }
  }
  return shown
}

function labelCandidates(n: number, plotWidth: number, xTicks: number[] | undefined, xEvery: number, mark: number | undefined) {
  const every = plotWidth > 0 && n > 1 ? Math.max(xEvery, Math.ceil((40 * (n - 1)) / plotWidth)) : xEvery
  const shownTicks = xTicks ? spacedTicks(xTicks, plotWidth, n) : new Set<number>()
  const labelled = (index: number) => {
    if (xTicks) return shownTicks.has(index)
    const offset = (((index - (mark ?? 0)) % every) + every) % every
    return offset === 0 || (index === n - 1 && offset >= every / 2)
  }
  return Array.from({ length: n }, (_, index) => index).filter(labelled)
}

function paddedRange(values: number[], zero: boolean) {
  let lo = Math.min(...values)
  let hi = Math.max(...values)
  if (zero) {
    lo = Math.min(lo, 0)
    hi = Math.max(hi, 0)
  }
  const pad = (hi - lo) * 0.08 || Math.max(Math.abs(hi) * 0.08, 1)
  return { lo: lo - pad, hi: hi + pad }
}

function xLabelStyle(index: number, n: number, at: number) {
  if (index === 0) return { left: 0 }
  if (index === n - 1) return { right: 0 }
  return { left: `${(at / W) * 100}%`, transform: "translateX(-50%)" }
}

export type LineSeries = {
  key: string
  values: Array<number | null>
  color?: string
  dash?: boolean
  width?: number
  step?: boolean
}

export type LineMarker = { key: string; index: number; value: number; group: string; ring?: boolean; color?: string }

export type LineBand = {
  key: string
  lo: Array<number | null>
  hi: Array<number | null>
  fill?: string
  clip?: "above" | "below"
  stepLo?: boolean
}

type LineChartProps = {
  labels: string[]
  series: LineSeries[]
  bands?: LineBand[]
  height?: number
  zero?: boolean
  mark?: number
  partial?: number
  idle?: number
  formatY: (value: number) => string
  xEvery?: number
  ticks?: number[]
  markers?: LineMarker[]
  focus?: ChartFocus
  tooltip: (index: number) => ReactNode
  onSelect?: (index: number) => void
}

function lineDrawing({
  labels,
  series,
  bands = [],
  height = 190,
  zero = false,
  mark,
  partial,
  formatY,
  markers = [],
  focus,
}: LineChartProps, hidden: boolean, clipId: string) {
  const seriesKey = series.map((entry) => `${entry.key}:${entry.values.join(",")}`).join("|")
  const H = height
  const n = labels.length
  const values = [...series.flatMap((entry) => entry.values), ...bands.flatMap((band) => [...band.lo, ...band.hi])].filter(
    (value): value is number => value !== null
  )
  if (!n || !values.length) return null
  const { lo, hi } = paddedRange(values, zero)
  const x = (index: number) => (n > 1 ? 8 + (index / (n - 1)) * (W - 16) : W / 2)
  const y = (value: number) => 6 + (1 - (value - lo) / (hi - lo)) * (H - 12)
  const { ticks, yLabels } = labelTicks(niceTicks(lo, hi, 3), hidden, formatY)
  const cut = partial ?? n

  const axis = (
    <div className={s.yax} style={{ height: H }} aria-hidden="true">
      {ticks.map((tick, index) => (
        <span key={tick} className={s.ylab} style={{ top: `${(y(tick) / H) * 100}%` }}>
          {yLabels[index]}
        </span>
      ))}
    </div>
  )
  const background = (
    <>
      {ticks.map((tick) => (
        <line key={tick} x1={0} x2={W} y1={y(tick)} y2={y(tick)} stroke="var(--grid)" vectorEffect="non-scaling-stroke" />
      ))}
      {zero && lo < 0 ? (
        <line x1={0} x2={W} y1={y(0)} y2={y(0)} stroke="var(--ink-3)" vectorEffect="non-scaling-stroke" />
      ) : null}
      {bands.map((band) =>
        runs(band.lo.map((value, index) => (value === null || band.hi[index] === null || index >= cut ? null : value))).map((run) => {
          const lo = run.flatMap((index, position) => {
            const point = `${x(index)},${y(band.lo[index] as number)}`
            return band.stepLo && position > 0 ? [`${x(index)},${y(band.lo[run[position - 1]] as number)}`, point] : [point]
          })
          const clip = `${clipId}${band.key}${run[0]}`
          const edge = band.clip === "above" ? 0 : H
          return (
            <g key={`${band.key}-${run[0]}`}>
              {band.clip ? (
                <clipPath id={clip}>
                  <polygon points={`${x(run[0])},${edge} ${lo.join(" ")} ${x(run[run.length - 1])},${edge}`} />
                </clipPath>
              ) : null}
              <polygon
                fill={band.fill ?? "var(--band)"}
                clipPath={band.clip && `url(#${clip})`}
                opacity={dimmed(focus, band.key) ? 0.22 : 1}
                points={[...run.map((index) => `${x(index)},${y(band.hi[index] as number)}`), ...[...lo].reverse()].join(" ")}
              />
            </g>
          )
        })
      )}
      {mark !== undefined ? (
        <line
          x1={x(mark)}
          x2={x(mark)}
          y1={0}
          y2={H}
          stroke="var(--ink-3)"
          strokeDasharray="2 3"
          vectorEffect="non-scaling-stroke"
        />
      ) : null}
    </>
  )
  const paths = (
    <>
      {series.map((entry) =>
        runs(entry.values)
          .flatMap((run) => [
            { run: run.filter((index) => index < cut), dash: entry.dash },
            { run: run.filter((index) => index >= cut - 1), dash: true },
          ])
          .filter(({ run }) => run.length > 1)
          .map(({ run, dash }) => (
            <polyline
              key={`${entry.key}-${run[0]}`}
              fill="none"
              stroke={entry.color ?? "var(--ink)"}
              strokeWidth={entry.width ?? 1.75}
              strokeDasharray={dash ? "4 4" : undefined}
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
              opacity={dimmed(focus, entry.key) ? 0.22 : 1}
              points={run
                .flatMap((index, position) => {
                  const point = `${x(index)},${y(entry.values[index] as number)}`
                  return entry.step && position > 0
                    ? [`${x(index)},${y(entry.values[run[position - 1]] as number)}`, point]
                    : [point]
                })
                .join(" ")}
            />
          ))
      )}
    </>
  )
  const markerNodes = markers.map((marker) => (
    <span
      key={marker.key}
      className={clsx(s.marker, marker.ring && s.markerRing)}
      style={{
        left: `${(x(marker.index) / W) * 100}%`,
        top: `${(y(marker.value) / H) * 100}%`,
        color: marker.color ?? "var(--ink)",
        opacity: dimmed(focus, marker.group) ? 0.22 : undefined,
      }}
    />
  ))
  return { seriesKey, n, H, x, y, yLabels, axis, background, paths, markerNodes }
}

export function LineChart(props: LineChartProps) {
  const hidden = usePrivacy()
  const clipId = useId()
  const drawing = useMemo(() => lineDrawing(props, hidden, clipId), [props, hidden, clipId])
  const { root, tip: hover, down, move, leave, cancel, tap, open } = useChartTip<number>(undefined, drawing?.seriesKey)
  const plotWidth = useInlineSize(root, drawing !== null)
  const { labels, ticks: xTicks, mark, xEvery = 1, series, idle, tooltip, onSelect } = props
  const xLabels = useMemo(() => {
    if (!drawing) return null
    const { n, x } = drawing
    const candidates = labelCandidates(n, plotWidth, xTicks, xEvery, mark)
    const shownLabels =
      plotWidth > 0
        ? fittingLabels(candidates, labels, (index) => (x(index) / W) * plotWidth, plotWidth, axisFont())
        : new Set(candidates)

    return (
      <div className={s.xlab} aria-hidden="true">
        {labels.map((label, index) =>
          shownLabels.has(index) ? (
            <span key={index} style={xLabelStyle(index, n, x(index))}>
              {label}
            </span>
          ) : null
        )}
      </div>
    )
  }, [drawing, labels, plotWidth, xTicks, xEvery, mark])
  if (!drawing) return null
  const { n, H, x, y, yLabels } = drawing
  const indexAt = (event: MouseEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const ratio = (event.clientX - box.left) / box.width
    return Math.max(0, Math.min(n - 1, n > 1 ? Math.round(((ratio * W - 8) / (W - 16)) * (n - 1)) : 0))
  }
  const selectAt = (index: number) => (onSelect ? () => onSelect(index) : undefined)
  const track = (event: PointerEvent<HTMLDivElement>) => {
    const index = indexAt(event)
    move(String(index), index, event, true, selectAt(index))
  }
  const active = hover?.item ?? idle

  return (
    <div
      ref={root}
      className={clsx(s.chartWrap, s.chartWrapY)}
      style={yAxisStyle(yLabels)}
      onPointerDownCapture={down}
    >
      {drawing.axis}
      <div
        className={s.plot}
        data-clickable={onSelect ? "" : undefined}
        onPointerMove={track}
        onPointerDown={track}
        onPointerLeave={leave}
        onPointerCancel={cancel}
        onClick={
          onSelect
            ? (event) => {
                const index = indexAt(event)
                tap(String(index), index, event, selectAt(index))
              }
            : undefined
        }
      >
        <svg className={s.chart} style={{ height: H }} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          {drawing.background}
          {hover ? (
            <line
              x1={x(hover.item)}
              x2={x(hover.item)}
              y1={0}
              y2={H}
              stroke="var(--ink-3)"
              vectorEffect="non-scaling-stroke"
            />
          ) : null}
          {drawing.paths}
        </svg>
        {drawing.markerNodes}
        {active !== undefined
          ? series.map((entry) => {
              const value = entry.values[active]
              return value === null || value === undefined ? null : (
                <span
                  key={entry.key}
                  className={s.dot}
                  style={{
                    left: `${(x(active) / W) * 100}%`,
                    top: `${(y(value) / H) * 100}%`,
                    background: entry.color ?? "var(--ink)",
                  }}
                />
              )
            })
          : null}
      </div>
      {xLabels}
      {hover ? (
        <PointerTip at={hover.at} open={open}>
          {tooltip(hover.item)}
        </PointerTip>
      ) : null}
    </div>
  )
}

export type BandSegment = { key: string; value: number; color: string; selectable?: boolean }
export type StackedRow = { key: string; label: ReactNode; total: ReactNode; segments: BandSegment[]; partial?: boolean }

export function StackedBands({
  rows,
  max,
  focus,
  tooltip,
  onSelect,
}: {
  rows: StackedRow[]
  max: number
  focus: ChartFocus
  tooltip: (row: StackedRow, segment: BandSegment) => ReactNode
  onSelect?: (row: StackedRow, segment: BandSegment) => void
}) {
  const rowsKey = rows.map((row) => `${row.key}:${row.segments.map((seg) => `${seg.key}=${seg.value}`).join(",")}`).join("|")
  const { root, tip, down, move, leave, tap, open } = useChartTip<{ row: StackedRow; segment: BandSegment }>(
    (hit) => focus.set(hit?.segment.key ?? null),
    rowsKey
  )
  return (
    <div ref={root} className={s.bands} onPointerDown={down} onPointerLeave={leave}>
      {rows.map((row) => (
        <div key={row.key} className={s.bandRow}>
          <span className={s.bandLabel}>{row.label}</span>
          <div className={s.track} aria-hidden="true">
            {(() => {
              const total = row.segments.reduce((sum, segment) => sum + segment.value, 0)
              const segments = row.segments.map((segment) => {
                const key = `${row.key}:${segment.key}`
                const width = row.partial ? (total ? segment.value / total : 0) : segment.value / max
                return (
                  <span
                    key={segment.key}
                    data-dim={dimmed(focus, segment.key) ? "" : undefined}
                    data-static={segment.selectable === false ? "" : undefined}
                    style={{ width: `${width * 100}%`, background: segment.color }}
                    onPointerMove={(event) => move(key, { row, segment }, event)}
                    onClick={(event) =>
                      tap(key, { row, segment }, event, onSelect && segment.selectable !== false ? () => onSelect(row, segment) : undefined)
                    }
                  />
                )
              })
              return row.partial ? (
                <span className={s.partialRun} style={{ width: `${(total / max) * 100}%` }}>
                  {segments}
                </span>
              ) : (
                segments
              )
            })()}
          </div>
          <span className={s.bandTotal}>{row.total}</span>
        </div>
      ))}
      {tip ? (
        <PointerTip at={tip.at} open={open}>
          {tooltip(tip.item.row, tip.item.segment)}
        </PointerTip>
      ) : null}
    </div>
  )
}

export type DonutItem = {
  key: string
  label: ReactNode
  value: number
  color: string
  amount: ReactNode
  share: string
  selectable?: boolean
}

function selectItem(item: DonutItem, onSelect?: (item: DonutItem) => void) {
  return onSelect && item.selectable !== false ? () => onSelect(item) : undefined
}

export function Donut({
  items,
  center,
  centerLabel,
  compact = false,
  focus,
  tooltip,
  onSelect,
}: {
  items: DonutItem[]
  center: ReactNode
  centerLabel?: ReactNode
  compact?: boolean
  focus: ChartFocus
  tooltip: (item: DonutItem) => ReactNode
  onSelect?: (item: DonutItem) => void
}) {
  const itemsKey = items.map((item) => `${item.key}:${item.value}`).join("|")
  const { root, tip, down, move, leave, tap, open } = useChartTip<DonutItem>((item) => focus.set(item?.key ?? null), itemsKey)
  const total = items.reduce((sum, item) => sum + item.value, 0)
  const R = 70
  const L = 2 * Math.PI * R
  const lengths = items.map((item) => (total ? (item.value / total) * L : 0))
  const offsets = lengths.map((_, index) => lengths.slice(0, index).reduce((sum, length) => sum + length, 0))
  const gap = items.length > 1 ? 1.5 : 0
  return (
    <div ref={root} className={clsx(s.donutWrap, compact && s.donutCompact)} onPointerDown={down}>
      <div className={s.donut} onPointerLeave={leave}>
        <svg width="180" height="180" viewBox="0 0 180 180" aria-hidden="true">
          {items.map((item, index) => (
            <circle
              key={item.key}
              r={R}
              cx={90}
              cy={90}
              fill="none"
              stroke={item.color}
              strokeWidth={22}
              strokeDasharray={`${Math.max(lengths[index] - gap, 0)} ${L}`}
              strokeDashoffset={-offsets[index]}
              data-dim={dimmed(focus, item.key) ? "" : undefined}
              data-static={item.selectable === false ? "" : undefined}
              onPointerMove={(event) => move(item.key, item, event)}
              onClick={(event) => tap(item.key, item, event, selectItem(item, onSelect))}
            />
          ))}
        </svg>
        <div className={s.donutCenter}>
          <div className={s.donutValue}>{center}</div>
          {centerLabel != null ? <div className={s.donutLabel}>{centerLabel}</div> : null}
        </div>
      </div>
      {compact ? (
        <div className={s.dlCompactWrap}>
          <ShareList items={items.slice(0, 5)} focus={focus} onLeave={leave} onSelect={onSelect} />
          {items.length > 5 ? <div className={s.dlMore}>{t("{value} more", { value: items.length - 5 })}</div> : null}
        </div>
      ) : (
        <ShareList items={items} focus={focus} onLeave={leave} onSelect={onSelect} />
      )}
      {tip ? (
        <PointerTip at={tip.at} open={open}>
          {tooltip(tip.item)}
        </PointerTip>
      ) : null}
    </div>
  )
}

const shareButton: CSSProperties = {
  display: "flex",
  alignItems: "center",
  maxWidth: "100%",
  margin: "-3px 0",
  padding: "3px 0",
  border: 0,
  background: "transparent",
  color: "inherit",
  font: "inherit",
  textAlign: "left",
  cursor: "pointer",
  outlineOffset: -2,
}

function ShareList({
  items,
  focus,
  onLeave,
  onSelect,
}: {
  items: DonutItem[]
  focus: ChartFocus
  onLeave: () => void
  onSelect?: (item: DonutItem) => void
}) {
  return (
    <div className={s.dl} role="list" onPointerLeave={onLeave}>
      {items.map((item) => {
        const dim = dimmed(focus, item.key) ? "" : undefined
        const select = selectItem(item, onSelect)
        const name = (
          <>
            <span aria-hidden="true" className={s.swatch} style={{ background: item.color }} />
            <span className={s.dlLabel}>{item.label}</span>
          </>
        )
        return (
          <div key={item.key} role="listitem" className={s.dlRow} onPointerEnter={() => focus.set(item.key)}>
            <span className={s.dlName} data-dim={dim}>
              {select ? (
                <button
                  type="button"
                  style={shareButton}
                  onClick={select}
                  onFocus={() => focus.set(item.key)}
                  onBlur={() => focus.set(null)}
                >
                  {name}
                </button>
              ) : (
                name
              )}
            </span>
            <span className={s.dlAmount} data-dim={dim}>
              {item.amount}
            </span>
            <span className={s.dlShare} data-dim={dim}>
              {item.share}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export function ShareBar({
  items,
  focus,
  tooltip,
  onSelect,
}: {
  items: DonutItem[]
  focus: ChartFocus
  tooltip: (item: DonutItem) => ReactNode
  onSelect?: (item: DonutItem) => void
}) {
  const itemsKey = items.map((item) => `${item.key}:${item.value}`).join("|")
  const { root, tip, down, move, leave, tap, open } = useChartTip<DonutItem>((item) => focus.set(item?.key ?? null), itemsKey)
  const total = items.reduce((sum, item) => sum + item.value, 0)
  return (
    <div ref={root} className={s.shareBar} onPointerDown={down}>
      <div className={clsx(s.track, s.trackTall)} aria-hidden="true" onPointerLeave={leave}>
        {items.map((item) => (
          <span
            key={item.key}
            data-dim={dimmed(focus, item.key) ? "" : undefined}
            data-static={item.selectable === false ? "" : undefined}
            style={{ width: `${total ? (item.value / total) * 100 : 0}%`, background: item.color }}
            onPointerMove={(event) => move(item.key, item, event)}
            onClick={(event) => tap(item.key, item, event, selectItem(item, onSelect))}
          />
        ))}
      </div>
      <ShareList items={items} focus={focus} onLeave={leave} onSelect={onSelect} />
      {tip ? (
        <PointerTip at={tip.at} open={open}>
          {tooltip(tip.item)}
        </PointerTip>
      ) : null}
    </div>
  )
}

export function BudgetBar({ ratio, over = false, pace }: { ratio: number; over?: boolean; pace?: number | null }) {
  return (
    <span className={s.bt} aria-hidden="true">
      <span className={clsx(s.bf, over && s.bfOver)} style={{ width: `${Math.min(Math.max(ratio, 0), 1) * 100}%` }} />
      {pace != null ? <span className={s.pace} style={{ left: `${Math.min(Math.max(pace, 0), 1) * 100}%` }} /> : null}
    </span>
  )
}

export function CardRow({ wide = false, children }: { wide?: boolean; children: ReactNode }) {
  return <div className={clsx(s.cardRow, wide && s.cardRowWide)}>{children}</div>
}

export function CardStack({ children }: { children: ReactNode }) {
  return <div className={s.cardStack}>{children}</div>
}

export type ColumnSeries = { key: string; values: Array<number | null>; color: string }

export function ColumnChart({
  labels,
  shortLabels,
  series,
  height = 150,
  formatY,
  focus,
  partial,
  negativeColor,
  minSpan = 0,
  tooltip,
  onSelect,
}: {
  labels: string[]
  shortLabels?: string[]
  series: ColumnSeries[]
  height?: number
  partial?: number
  formatY: (value: number) => string
  focus?: ChartFocus
  negativeColor?: string
  minSpan?: number
  tooltip: (index: number) => ReactNode
  onSelect?: (index: number) => void
}) {
  const hidden = usePrivacy()
  const seriesKey = series.map((entry) => `${entry.key}:${entry.values.join(",")}`).join("|")
  const { root, tip: hover, down, move, leave, tap, open } = useChartTip<number>(undefined, seriesKey)
  const totals = labels.map((_, index) => series.reduce((sum, entry) => sum + (entry.values[index] ?? 0), 0))
  const signed = negativeColor !== undefined
  let bottom = signed ? Math.min(...totals, 0) * 1.06 : 0
  let top = Math.max(...totals, 0) * 1.06 || (bottom < 0 ? 0 : 1)
  if (top - bottom < minSpan) {
    if (top >= -bottom) top = bottom + minSpan
    else bottom = top - minSpan
  }
  const span = top - bottom
  const at = (value: number) => (value - bottom) / span
  const { ticks, yLabels } = labelTicks(niceTicks(bottom, top, 4), hidden, formatY)
  const columns = { "--n": labels.length } as CSSProperties
  const width = useInlineSize(root)
  const short = Boolean(shortLabels) && width > 0 && (width - 56) / labels.length < 30
  return (
    <div
      ref={root}
      className={clsx(s.chartWrap, s.chartWrapY)}
      style={yAxisStyle(yLabels)}
      onPointerDown={down}
      onPointerLeave={leave}
    >
      <div className={s.yax} style={{ height }} aria-hidden="true">
        {ticks.map((tick, index) => (
          <span key={tick} className={s.ylab} style={{ top: `${(1 - at(tick)) * 100}%` }}>
            {yLabels[index]}
          </span>
        ))}
      </div>
      <div className={s.plot} style={{ height }} aria-hidden="true">
        {ticks.map((tick) => (
          <i key={tick} className={clsx(s.gridline, signed && tick === 0 && s.gridlineZero)} style={{ bottom: `${at(tick) * 100}%` }} />
        ))}
        <div className={s.cols} style={columns}>
          {labels.map((_, index) => (
            <div
              key={index}
              data-clickable={onSelect ? "" : undefined}
              onPointerMove={(event) => move(String(index), index, event)}
              onClick={(event) => tap(String(index), index, event, onSelect && (() => onSelect(index)))}
            >
              {(() => {
                const inProgress = partial !== undefined && index >= partial
                if (signed) {
                  const value = series[0].values[index]
                  return value === null ? null : (
                    <span
                      className={clsx(s.colSigned, inProgress && s.colSignedPartial)}
                      data-dim={hover !== null && hover.item !== index ? "" : undefined}
                      style={{
                        bottom: `${at(Math.min(value, 0)) * 100}%`,
                        height: `${(Math.abs(value) / span) * 100}%`,
                        background: value < 0 ? negativeColor : series[0].color,
                      }}
                    />
                  )
                }
                const total = series.reduce((sum, entry) => sum + (entry.values[index] ?? 0), 0)
                const segments = series.map((entry) => (
                  <span
                    key={entry.key}
                    data-dim={dimmed(focus, entry.key) || (hover !== null && hover.item !== index) ? "" : undefined}
                    style={{
                      height: `${(inProgress ? (total ? (entry.values[index] ?? 0) / total : 0) : (entry.values[index] ?? 0) / top) * 100}%`,
                      background: entry.color,
                    }}
                  />
                ))
                return inProgress && total ? (
                  <span className={s.partialRun} style={{ height: `${(total / top) * 100}%` }}>
                    {segments}
                  </span>
                ) : (
                  segments
                )
              })()}
            </div>
          ))}
        </div>
      </div>
      <div className={s.colLabels} style={columns} aria-hidden="true">
        {labels.map((label, index) => (
          <span key={index} data-short={shortLabels?.[index]}>
            {short ? shortLabels?.[index] : label}
          </span>
        ))}
      </div>
      {hover ? (
        <PointerTip at={hover.at} open={open}>
          {tooltip(hover.item)}
        </PointerTip>
      ) : null}
    </div>
  )
}

export function WeekdayBars({
  values,
  labels,
  marked,
  heading,
  summary,
  tooltip,
}: {
  values: number[]
  labels: string[]
  marked: number[]
  heading: ReactNode
  summary: ReactNode
  tooltip: (index: number) => ReactNode
}) {
  const { root, tip: hover, down, move, leave, tap } = useChartTip<number>(undefined, values.join(","))
  const max = Math.max(...values, 0) || 1
  return (
    <div ref={root} className={s.chartWrap} onPointerDown={down} onPointerLeave={leave}>
      <div className={s.wkdHead}>
        <span className={s.muted}>{heading}</span>
        <span className={s.sp} />
        <span>{summary}</span>
      </div>
      <div className={s.wkd} aria-hidden="true">
        {values.map((value, index) => (
          <div
            key={labels[index] + index}
            onPointerMove={(event) => move(String(index), index, event)}
            onClick={(event) => tap(String(index), index, event)}
          >
            <span
              className={clsx(marked.includes(index) && s.wkdMarked)}
              style={{
                height: `${(value / max) * 100}%`,
                opacity: hover !== null && hover.item !== index ? 0.22 : undefined,
                transition: "opacity 120ms ease",
              }}
            />
          </div>
        ))}
      </div>
      <div className={s.wkdLabels} aria-hidden="true">
        {labels.map((label, index) => (
          <span key={label + index}>{label}</span>
        ))}
      </div>
      {hover ? <PointerTip at={hover.at}>{tooltip(hover.item)}</PointerTip> : null}
    </div>
  )
}

export function ChartLoading(
  props: { height: number; axis?: "line" | "columns"; text?: string } | { bands: number } | { children: ReactNode }
) {
  return (
    <div className={s.chartLoading}>
      <div className={s.chartLoadingFrame} aria-hidden="true">
        {"height" in props ? (
          <>
            <div style={{ height: props.height }} />
            {props.axis === "columns" ? (
              <div className={s.colLabels}>
                <span>&nbsp;</span>
              </div>
            ) : (
              <div className={s.xlab} />
            )}
          </>
        ) : "bands" in props ? (
          <>
            <div className={s.bands}>
              {Array.from({ length: props.bands }, (_, index) => (
                <div key={index} className={s.bandRow}>
                  <span className={s.bandLabel}>&nbsp;</span>
                  <div className={s.track} />
                  <span />
                </div>
              ))}
            </div>
            <div className={s.legend}>
              <span className={s.legendItem}>
                <Swatch color="transparent" />
                &nbsp;
              </span>
            </div>
          </>
        ) : (
          props.children
        )}
      </div>
      <EmptyState inline>{"text" in props && props.text ? props.text : t("Loading…")}</EmptyState>
    </div>
  )
}

export function ChartWithAside({ chart, aside }: { chart: ReactNode; aside: ReactNode }) {
  return (
    <div className={s.chartAside}>
      <div>{chart}</div>
      {aside}
    </div>
  )
}
