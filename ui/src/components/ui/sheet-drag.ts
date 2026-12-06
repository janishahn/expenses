import { useRef, type PointerEvent } from "react"

type Drag = { id: number; startY: number; base: number; samples: { y: number; t: number }[] }

// Release velocity is measured over this window, so a drag that slows before release does not fling.
const VELOCITY_WINDOW = 80

// The sheet's current vertical offset, mid-animation or mid-transition included.
function visualOffset(el: HTMLElement) {
  const transform = getComputedStyle(el).transform
  return transform === "none" ? 0 : new DOMMatrix(transform).m42
}

// Mobile sheets dismiss on a downward flick or a long drag from their top row. Grabbing a sheet
// while it opens or springs back continues from where it is.
export function useSheetDrag(enabled: boolean, onDismiss: () => void) {
  const ref = useRef<HTMLDivElement | null>(null)
  const overlayRef = useRef<HTMLDivElement | null>(null)
  const drag = useRef<Drag | null>(null)

  const reset = () => {
    const el = ref.current
    if (el) {
      // Reduced motion drops the spring back; the scrim still fades.
      el.style.transition = matchMedia("(prefers-reduced-motion: reduce)").matches ? "none" : "transform 200ms var(--ease-drawer)"
      el.style.transform = ""
    }
    const overlay = overlayRef.current
    if (overlay) {
      overlay.style.transition = "opacity 200ms var(--ease-drawer)"
      overlay.style.opacity = ""
    }
  }

  // Stops the sheet and scrim where they are, mid-open included, and returns the sheet's offset.
  const hold = (el: HTMLElement) => {
    const base = visualOffset(el)
    el.getAnimations().forEach((animation) => animation.cancel())
    el.style.transition = "none"
    el.style.transform = base ? `translateY(${base}px)` : ""
    const overlay = overlayRef.current
    if (overlay) {
      const opacity = getComputedStyle(overlay).opacity
      overlay.getAnimations().forEach((animation) => animation.cancel())
      overlay.style.transition = "none"
      overlay.style.opacity = opacity
    }
    return base
  }

  // A sheet that stays open after a close, such as an edited entry asking before it discards, springs back.
  const springBackIfOpen = () =>
    requestAnimationFrame(() => {
      if (ref.current?.dataset.state === "open") reset()
    })

  // Call before closing: a sheet closed while it is still moving leaves from where it is instead of jumping open first.
  const beforeClose = () => {
    const el = ref.current
    if (!enabled || !el || el.dataset.state !== "open" || !el.getAnimations().length) return
    hold(el)
    springBackIfOpen()
  }

  const handleProps = enabled
    ? {
        onPointerDown: (event: PointerEvent<HTMLElement>) => {
          const el = ref.current
          // A closing sheet is left to finish its exit.
          if (!el || el.dataset.state === "closed" || drag.current || (event.target as HTMLElement).closest("button, input, a")) return
          const base = hold(el)
          drag.current = { id: event.pointerId, startY: event.clientY, base, samples: [{ y: event.clientY, t: event.timeStamp }] }
          event.currentTarget.setPointerCapture(event.pointerId)
        },
        onPointerMove: (event: PointerEvent<HTMLElement>) => {
          const current = drag.current
          const el = ref.current
          if (!current || event.pointerId !== current.id || !el) return
          current.samples.push({ y: event.clientY, t: event.timeStamp })
          while (current.samples.length > 2 && event.timeStamp - current.samples[0].t > VELOCITY_WINDOW) current.samples.shift()
          const dy = current.base + event.clientY - current.startY
          // Dragging up is damped instead of stopped.
          const offset = dy > 0 ? dy : -Math.sqrt(-dy) * 2
          el.style.transform = `translateY(${offset}px)`
          if (overlayRef.current) overlayRef.current.style.opacity = String(Math.max(0, 1 - Math.max(offset, 0) / el.offsetHeight))
        },
        onPointerUp: (event: PointerEvent<HTMLElement>) => {
          const current = drag.current
          if (!current || event.pointerId !== current.id) return
          drag.current = null
          // A sheet caught mid-open and released without moving opens fully.
          const moved = event.clientY - current.startY
          const dy = moved > 4 ? current.base + moved : moved
          const recent = current.samples.filter((sample) => event.timeStamp - sample.t <= VELOCITY_WINDOW)
          const first = recent[0] ?? { y: event.clientY, t: event.timeStamp }
          const velocity = (event.clientY - first.y) / Math.max(event.timeStamp - first.t, 1)
          const distance = Math.min(120, (ref.current?.offsetHeight ?? 0) * 0.35)
          if (dy > distance || (dy > 12 && velocity > 0.11)) {
            onDismiss()
            springBackIfOpen()
          } else {
            reset()
          }
        },
        onPointerCancel: (event: PointerEvent<HTMLElement>) => {
          if (event.pointerId !== drag.current?.id) return
          drag.current = null
          reset()
        },
      }
    : {}

  return { ref, overlayRef, handleProps, beforeClose }
}
