import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"

export function useLatest<T>(value: T) {
  const latest = useRef(value)
  useLayoutEffect(() => {
    latest.current = value
  })
  return latest
}

export function useDebouncedValue<T>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delay)
    return () => window.clearTimeout(timer)
  }, [value, delay])
  return settled
}

export function useWindowKeyDown(onKeyDown: (event: KeyboardEvent) => void, enabled = true) {
  const latest = useLatest(onKeyDown)
  useEffect(() => {
    if (!enabled) return
    const listener = (event: KeyboardEvent) => latest.current(event)
    window.addEventListener("keydown", listener)
    return () => window.removeEventListener("keydown", listener)
  }, [enabled, latest])
}

const OPEN_LAYER = "[role='dialog'][data-state='open'], [role='alertdialog'], [data-radix-popper-content-wrapper]"

export function useSearchKey(onOpen: () => void) {
  useWindowKeyDown((event) => {
    if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return
    const target = event.target instanceof HTMLElement ? event.target : null
    if (
      target?.isContentEditable ||
      target?.closest("input, textarea, select, [role='dialog'], [role='menu']") ||
      document.querySelector(OPEN_LAYER)
    )
      return
    event.preventDefault()
    onOpen()
  })
}

export function useOnVisible(onVisible: () => void) {
  const latest = useLatest(onVisible)
  useEffect(() => {
    const listener = () => {
      if (document.visibilityState === "visible") latest.current()
    }
    document.addEventListener("visibilitychange", listener)
    return () => document.removeEventListener("visibilitychange", listener)
  }, [latest])
}

export function useTimeout() {
  const timer = useRef(0)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  return useMemo(
    () => ({
      start(callback: () => void, delay: number) {
        window.clearTimeout(timer.current)
        timer.current = window.setTimeout(callback, delay)
      },
      clear() {
        window.clearTimeout(timer.current)
      },
    }),
    []
  )
}

export function useObjectUrls() {
  const [urls] = useState(() => new Set<string>())
  useEffect(
    () => () => {
      for (const url of urls) URL.revokeObjectURL(url)
      urls.clear()
    },
    [urls]
  )
  return useMemo(
    () => ({
      create(file: Blob): string {
        const url = URL.createObjectURL(file)
        urls.add(url)
        return url
      },
      revoke(url: string) {
        URL.revokeObjectURL(url)
        urls.delete(url)
      },
    }),
    [urls]
  )
}

export function useUnmount(onUnmount: () => void) {
  const latest = useLatest(onUnmount)
  useEffect(() => () => latest.current(), [latest])
}

export function useIsMounted(): () => boolean {
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  return useCallback(() => mounted.current, [])
}

export function useMountTask(task: (signal: AbortSignal) => void) {
  const latest = useLatest(task)
  useEffect(() => {
    const controller = new AbortController()
    latest.current(controller.signal)
    return () => controller.abort()
  }, [latest])
}

export function useOnce(ready: boolean, task: () => void) {
  const done = useRef(false)
  const latest = useLatest(task)
  useEffect(() => {
    if (!ready || done.current) return
    done.current = true
    latest.current()
  }, [ready, latest])
}
