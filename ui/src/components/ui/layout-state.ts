import { useEffect, useState, useSyncExternalStore } from "react"

const LOADING_DELAY_MS = 250

let visibleLoaders = 0

export function useLoadingDelayElapsed(): boolean {
  const [elapsed, setElapsed] = useState(() => visibleLoaders > 0)
  useEffect(() => {
    if (!elapsed) {
      const timeout = window.setTimeout(() => setElapsed(true), LOADING_DELAY_MS)
      return () => window.clearTimeout(timeout)
    }
    visibleLoaders += 1
    return () => {
      visibleLoaders -= 1
    }
  }, [elapsed])
  return elapsed
}

const DESKTOP_QUERY = "(min-width: 861px)"

function subscribeDesktop(notify: () => void) {
  const media = window.matchMedia(DESKTOP_QUERY)
  media.addEventListener("change", notify)
  return () => media.removeEventListener("change", notify)
}

export function useIsDesktop(): boolean {
  return useSyncExternalStore(
    subscribeDesktop,
    () => window.matchMedia(DESKTOP_QUERY).matches,
    () => true
  )
}

let bottomLayers = 0
const layerSubscribers = new Set<() => void>()

function subscribeLayers(notify: () => void) {
  layerSubscribers.add(notify)
  return () => layerSubscribers.delete(notify)
}

export function useBottomLayerActive(): boolean {
  return useSyncExternalStore(subscribeLayers, () => bottomLayers > 0, () => false)
}

export function useBottomLayer(active: boolean) {
  useEffect(() => {
    if (!active) return
    bottomLayers += 1
    layerSubscribers.forEach((notify) => notify())
    return () => {
      bottomLayers -= 1
      layerSubscribers.forEach((notify) => notify())
    }
  }, [active])
}
