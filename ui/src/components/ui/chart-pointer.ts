import {
  createContext,
  useCallback,
  useEffect,
  useRef,
  useState,
  type MouseEvent,
  type PointerEvent,
  type RefObject,
} from "react"
import s from "./kit.module.css"

// Where a chart's floating tooltip sits, relative to the chart root. It follows the
// pointer, flips to the pointer's left when the right side is short of room for it,
// and above the pointer when the scroll area or viewport ends below it.
export type PointerAt = { x: number; y: number; flip: boolean; above: boolean }

// About the width of a tooltip with a category name and an amount.
const TIP_ROOM = 220
// About the height of a tooltip with a few rows and its Transactions link.
const TIP_DROP = 130

export function pointerAt(event: { clientX: number; clientY: number }, root: Element): PointerAt {
  const box = root.getBoundingClientRect()
  const x = event.clientX - box.left
  const right = box.width - x
  const clip = root.closest(`.${s.content}`)?.getBoundingClientRect()
  const below = Math.min(clip?.bottom ?? window.innerHeight, window.innerHeight) - event.clientY
  const above = event.clientY - Math.max(clip?.top ?? 0, 0)
  return {
    x,
    y: event.clientY - box.top,
    flip: x > box.width * 0.6 || (right < TIP_ROOM && x > right),
    above: below < TIP_DROP && above > below,
  }
}

// The pinned touch tooltip's drill-down, rendered by ChartTooltip as its Transactions link.
export const TipOpen = createContext<(() => void) | null>(null)

export type ChartTip<T> = { key: string; item: T; at: PointerAt; pinned: boolean; select?: () => void }

// A chart's tooltip. A mouse or pen shows it on hover and drills in on click. A finger
// pins it with the first tap, drills in with a second tap on the same mark or the
// tooltip's link, and dismisses it with a tap outside the chart or Escape.
// `onShow` follows the shown item, such as to focus its category.
export function useChartTip<T>(onShow?: (item: T | null) => void, resetKey?: unknown) {
  const root = useRef<HTMLDivElement>(null)
  const [tip, setTip] = useState<ChartTip<T> | null>(null)
  const current = useRef<ChartTip<T> | null>(null)
  // The tooltip as the press began, so a mark that a scrubbing finger pins on the way down
  // does not count as already tapped.
  const pressed = useRef<ChartTip<T> | null>(null)
  const touch = useRef(false)
  const show = useCallback(
    (next: ChartTip<T> | null) => {
      current.current = next
      setTip(next)
      onShow?.(next?.item ?? null)
    },
    [onShow]
  )
  const showRef = useRef(show)
  useEffect(() => {
    showRef.current = show
  }, [show])
  const lastReset = useRef(resetKey)
  useEffect(() => {
    if (Object.is(lastReset.current, resetKey)) return
    lastReset.current = resetKey
    if (current.current?.pinned) showRef.current(null)
  }, [resetKey])
  const pinned = tip?.pinned ?? false
  useEffect(() => {
    if (!pinned) return
    const outside = (event: globalThis.PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) show(null)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") show(null)
    }
    document.addEventListener("pointerdown", outside)
    document.addEventListener("keydown", escape)
    return () => {
      document.removeEventListener("pointerdown", outside)
      document.removeEventListener("keydown", escape)
    }
  }, [pinned, show])
  // On the chart root, before any mark's own handler (a capture handler where marks act on
  // pointerdown): remembers whether the next click comes from a finger.
  const down = useCallback((event: PointerEvent) => {
    touch.current = event.pointerType === "touch"
    pressed.current = current.current
  }, [])
  // Hover. A finger only moves a tooltip when `drag` is set, such as scrubbing a line; the
  // tooltip it pins then links to `select`.
  const move = useCallback(
    (key: string, item: T, event: PointerEvent, drag = false, select?: () => void) => {
      const finger = event.pointerType === "touch"
      if (!root.current || (finger && !drag)) return
      show({ key, item, at: pointerAt(event, root.current), pinned: finger, select })
    },
    [show]
  )
  const leave = useCallback(() => {
    if (!current.current?.pinned) show(null)
  }, [show])
  // A finger that starts scrolling drops the tooltip it pinned on the way down.
  const cancel = useCallback(() => show(null), [show])
  const tap = useCallback(
    (key: string, item: T, event: MouseEvent, select?: () => void) => {
      const last = pressed.current
      if (!touch.current || (select && last?.pinned && last.key === key)) {
        select?.()
        return
      }
      if (root.current) show({ key, item, at: pointerAt(event, root.current), pinned: true, select })
    },
    [show]
  )
  return { root, tip, down, move, leave, cancel, tap, open: tip?.pinned ? tip.select : undefined }
}

// The element's content width, 0 until measured. `active` re-attaches once a chart that
// rendered nothing gets data.
export function useInlineSize(ref: RefObject<HTMLElement | null>, active = true): number {
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref, active])
  return width
}
