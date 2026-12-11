import { t } from "../i18n/messages"
import { useRef, useState } from "react"
import { useLatest } from "../components/ui/hooks"
import { apiFetch, getApiErrorMessage } from "./api"

type Entered<Payload> = { changes: Partial<Payload>; saved: boolean }

export function useQueuedSave<Source, Payload extends Partial<Source>, Field extends string>({
  url,
  source,
  toPayload,
  onSaved,
  reload,
  draftFields = [],
}: {
  url: string
  source: Source
  toPayload: (source: Source) => Payload
  onSaved: () => void
  reload?: () => Promise<Source>
  draftFields?: readonly Field[]
}) {
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({})
  const [entered, setEntered] = useState<ReadonlyMap<Field, Entered<Payload>>>(new Map())
  const latestSource = useLatest(source)
  const known = useRef({ source, payload: toPayload(source), stale: false })
  const setKnown = (payload: Payload, stale: boolean) => {
    known.current = { source: latestSource.current, payload, stale }
  }
  const currentKnown = () => {
    if (known.current.source !== latestSource.current) setKnown(toPayload(latestSource.current), false)
    return known.current
  }
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const [loaded, setLoaded] = useState(source)
  if (loaded !== source) {
    setLoaded(source)
    if ([...entered.values()].some((entry) => entry.saved)) {
      setEntered(new Map([...entered].filter(([, entry]) => !entry.saved)))
    }
  }

  const setError = (field: Field, message: string | null) =>
    setErrors((current) => ({ ...current, [field]: message ?? undefined }))

  const save = (field: Field, changes: Partial<Payload>): Promise<boolean> => {
    const shown = !draftFields.includes(field)
    if (shown) setEntered((current) => new Map(current).set(field, { changes, saved: false }))
    setError(field, null)
    const run = queue.current.then(async () => {
      if (reload && currentKnown().stale) {
        try {
          setKnown(toPayload(await reload()), false)
        } catch (failure) {
          setError(field, getApiErrorMessage(failure, t("Unable to save the change.")))
          return false
        }
      }
      const payload = { ...currentKnown().payload, ...changes }
      try {
        await apiFetch(url, { method: "PUT", body: JSON.stringify(payload) })
      } catch (failure) {
        setError(field, getApiErrorMessage(failure, t("Unable to save the change.")))
        return false
      }
      setKnown(payload, false)
      if (reload) {
        try {
          setKnown(toPayload(await reload()), false)
        } catch {
          setKnown(payload, true)
        }
      }
      setError(field, null)
      if (shown) {
        setEntered((current) =>
          current.get(field)?.changes === changes ? new Map(current).set(field, { changes, saved: true }) : current
        )
      }
      onSaved()
      return true
    })
    queue.current = run
    return run
  }
  const view = [...entered.values()].reduce<Source>((record, entry) => ({ ...record, ...entry.changes }), source)
  return { view, errors, setError, save }
}
