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

export type PointerAt = { x: number; y: number; flip: boolean; above: boolean }

const TIP_ROOM = 220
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

export const TipOpen = createContext<(() => void) | null>(null)

export type ChartTip<T> = { key: string; item: T; at: PointerAt; pinned: boolean; select?: () => void }

export function useChartTip<T>(onShow?: (item: T | null) => void, resetKey?: unknown) {
  const root = useRef<HTMLDivElement>(null)
  const [tip, setTip] = useState<ChartTip<T> | null>(null)
  const current = useRef<ChartTip<T> | null>(null)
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
  const down = useCallback((event: PointerEvent) => {
    touch.current = event.pointerType === "touch"
    pressed.current = current.current
  }, [])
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
