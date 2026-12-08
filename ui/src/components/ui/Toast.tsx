import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import clsx from "clsx"
import { t } from "../../i18n/messages"
import { Button } from "./Button"
import { currentToast, dismissToast, subscribeToasts, type ActiveToast } from "./toast-store"
import s from "./kit.module.css"

function runAction(toast: ActiveToast) {
  dismissToast(toast.id)
  toast.action?.onClick()
}

// Mounted once by the app frame; shows the latest toast from showToast().
export function ToastHost() {
  const toast = useSyncExternalStore(subscribeToasts, currentToast, currentToast)
  // Pointer or focus on the toast holds its timer, so there is time to read it and reach Undo.
  const [hold, setHold] = useState({ id: 0, hover: false, focus: false })
  const paused = toast !== null && hold.id === toast.id && (hold.hover || hold.focus)
  const remaining = useRef({ id: 0, ms: 0 })

  useEffect(() => {
    if (!toast || paused) return
    if (remaining.current.id !== toast.id) remaining.current = { id: toast.id, ms: toast.action ? 6000 : 4000 }
    const entry = remaining.current
    const started = performance.now()
    const timer = window.setTimeout(() => dismissToast(toast.id), entry.ms)
    return () => {
      window.clearTimeout(timer)
      entry.ms -= performance.now() - started
    }
  }, [toast, paused])

  // ⌘Z or Ctrl+Z runs the toast's Undo, unless a text field has focus and owns the shortcut.
  useEffect(() => {
    if (toast?.action?.label !== t("Undo")) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.shiftKey || event.altKey || !(event.metaKey || event.ctrlKey)) return
      if (event.key.toLowerCase() !== "z") return
      const target = event.target instanceof HTMLElement ? event.target : null
      if (target?.closest("input, textarea, select, [contenteditable]:not([contenteditable='false'])")) return
      event.preventDefault()
      runAction(toast)
    }
    document.addEventListener("keydown", onKeyDown)
    return () => document.removeEventListener("keydown", onKeyDown)
  }, [toast])

  const setHeld = (key: "hover" | "focus", value: boolean) => {
    if (!toast) return
    setHold((current) => ({ ...(current.id === toast.id ? current : { hover: false, focus: false }), id: toast.id, [key]: value }))
  }

  // The live region stays mounted so screen readers announce each new message.
  return (
    // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Hover and focus only pause the timer.
    <div
      role="status"
      aria-live="polite"
      className={toast ? clsx(s.floatLayer, s.toast) : "sr-only"}
      onMouseEnter={() => setHeld("hover", true)}
      onMouseLeave={() => setHeld("hover", false)}
      onFocus={() => setHeld("focus", true)}
      onBlur={() => setHeld("focus", false)}
    >
      {toast ? (
        <>
          <span className={s.toastText}>{toast.message}</span>
          {toast.action ? (
            <Button variant="quiet" onClick={() => runAction(toast)}>
              {toast.action.label}
            </Button>
          ) : null}
        </>
      ) : null}
    </div>
  )
}
