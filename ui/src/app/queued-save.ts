import { t } from "../i18n/messages"
import { useRef, useState } from "react"
import { useLatest } from "../components/ui/hooks"
import { apiFetch, getApiErrorMessage } from "./api"

type Entered<Payload> = { changes: Partial<Payload>; saved: boolean }

// Saves one record's edits at once with the full PUT body. Saves run one after another, each
// building on the last saved body, so quick edits to different fields do not undo each other.
// Errors are kept per field. `view` is the record with entered values applied: shown while they
// save, kept with the error when they fail, and replaced once the record reloads. Fields whose
// editors keep their own draft stay as stored, so the draft is compared with the stored value.
export function useQueuedSave<Source, Payload extends Partial<Source>, Field extends string>({
  url,
  source,
  toPayload,
  onSaved,
  reload,
  draftFields = [],
}: {
  url: string
  // The record as last loaded; a refetch replaces the saved body.
  source: Source
  toPayload: (source: Source) => Payload
  onSaved: () => void
  // The record as stored after a save, for records whose server derives fields from the
  // saved ones. Later queued saves build on it instead of the body that was sent.
  reload?: () => Promise<Source>
  draftFields?: readonly Field[]
}) {
  const [errors, setErrors] = useState<Partial<Record<Field, string>>>({})
  const [entered, setEntered] = useState<ReadonlyMap<Field, Entered<Payload>>>(new Map())
  // The last saved body, and the record as loaded when it was set. A record loaded since then
  // replaces it. `stale`: a failed reload left it without the fields the server derived.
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
  // A reload shows the saved values itself.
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
      // Saves run in order, so this one supersedes an earlier failure of the field.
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
