import { language, t } from "../i18n/messages"
import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { CurrencyCircleDollarIcon } from "@phosphor-icons/react/CurrencyCircleDollar"
import {
  ALL_PHOSPHOR_ICON_KEYS,
  ICON_SEARCH_TEXT,
  loadCsrIcon,
  resolvePhosphorIconKey,
  isValidPhosphorIconKey,
} from "./phosphorUtils"
import {
  CURATED_CATEGORY_ICONS,
  DEFAULT_CATEGORY_ICON_KEY,
  iconLabel,
} from "./categoryIconsCatalog"
import { Button } from "./ui/Button"
import { EmptyState } from "./ui/EmptyState"
import { useDebouncedValue } from "./ui/hooks"
import { IconChoice, IconGrid } from "./ui/IconGrid"
import { TextField } from "./ui/TextField"

const RECENT_ICONS_STORAGE_KEY = "ew.recentCategoryIcons.v2"
const RECENT_ICONS_LIMIT = 12
const SEARCH_PAGE_SIZE = 48

let germanSearchText: Record<string, string> | undefined

function readRecentIcons(): string[] {
  const raw = window.localStorage.getItem(RECENT_ICONS_STORAGE_KEY)
  if (!raw) {
    return []
  }
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      return []
    }
    const recent = parsed.filter(
      (item): item is string =>
        typeof item === "string" && isValidPhosphorIconKey(item)
    )
    return recent.slice(0, RECENT_ICONS_LIMIT)
  } catch (error) {
    if (error instanceof SyntaxError || error instanceof DOMException) {
      return []
    }
    throw error
  }
}

function writeRecentIcons(icons: string[]): void {
  try {
    window.localStorage.setItem(RECENT_ICONS_STORAGE_KEY, JSON.stringify(icons))
  } catch (error) {
    if (error instanceof DOMException) {
      return
    }
    throw error
  }
}

function PickerIconGlyph({ iconKey }: { iconKey: string }) {
  const resolvedIconKey = resolvePhosphorIconKey(iconKey)
  const displayIconKey = resolvedIconKey ?? DEFAULT_CATEGORY_ICON_KEY
  const curatedIcon = CURATED_CATEGORY_ICONS[displayIconKey]
  const { data: dynamicIcon } = useQuery({
    queryKey: ["picker-icon", displayIconKey],
    queryFn: () => loadCsrIcon(displayIconKey),
    enabled: curatedIcon === undefined,
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
    placeholderData: undefined,
  })

  if (curatedIcon) {
    const CuratedIcon = curatedIcon
    return <CuratedIcon aria-hidden="true" />
  }
  if (dynamicIcon) {
    const Icon = dynamicIcon
    return <Icon aria-hidden="true" />
  }
  return <CurrencyCircleDollarIcon aria-hidden="true" />
}

// Loaded on demand: searching every Phosphor icon needs the full icon metadata.
// An empty search shows recent picks, then the curated category icons.
export default function IconPicker({ value, onPick }: { value: string | null; onPick: (iconKey: string) => void }) {
  const [query, setQuery] = useState("")
  const debouncedQuery = useDebouncedValue(query, 120)
  const [resultLimit, setResultLimit] = useState(SEARCH_PAGE_SIZE)
  const [recentIcons] = useState<string[]>(() => readRecentIcons())

  const normalizedQuery = debouncedQuery.trim().toLowerCase()
  const searchResults = useMemo(() => {
    if (!normalizedQuery) return []
    const queryParts = normalizedQuery.split(/\s+/).filter((part) => part.length > 0)
    if (language === "de") {
      germanSearchText ??= Object.fromEntries(ALL_PHOSPHOR_ICON_KEYS.map((key) => [key, iconLabel(key).toLowerCase()]))
    }
    return ALL_PHOSPHOR_ICON_KEYS.filter(
      (iconKey) => iconKey.includes(normalizedQuery) || queryParts.every(
        (part) => ICON_SEARCH_TEXT[iconKey].includes(part) || germanSearchText?.[iconKey].includes(part)
      )
    )
  }, [normalizedQuery])

  const pick = (iconKey: string) => {
    const resolvedIconKey = resolvePhosphorIconKey(iconKey) ?? DEFAULT_CATEGORY_ICON_KEY
    writeRecentIcons([resolvedIconKey, ...recentIcons.filter((item) => item !== resolvedIconKey)].slice(0, RECENT_ICONS_LIMIT))
    onPick(resolvedIconKey)
  }

  const selectedIconKey = resolvePhosphorIconKey(value)
  const icons = normalizedQuery
    ? searchResults.slice(0, resultLimit)
    : Array.from(new Set([...recentIcons, ...Object.keys(CURATED_CATEGORY_ICONS)]))

  return (
    <>
      <TextField
        autoFocus
        type="search"
        aria-label={t("Search icons")}
        placeholder={t("Search icons")}
        value={query}
        onChange={(event) => {
          setQuery(event.target.value)
          setResultLimit(SEARCH_PAGE_SIZE)
        }}
        onClear={() => setQuery("")}
      />
      {icons.length ? (
        <IconGrid label={normalizedQuery ? t("Matching icons") : t("Suggested icons")}>
          {icons.map((iconKey) => (
            <IconChoice
              key={iconKey}
              label={iconLabel(iconKey)}
              selected={iconKey === selectedIconKey}
              onSelect={() => pick(iconKey)}
            >
              <PickerIconGlyph iconKey={iconKey} />
            </IconChoice>
          ))}
        </IconGrid>
      ) : (
        <EmptyState inline>{t("No icons found.")}</EmptyState>
      )}
      {normalizedQuery && searchResults.length > resultLimit ? (
        <Button variant="ghost" size="small" onClick={() => setResultLimit((previous) => previous + SEARCH_PAGE_SIZE)}>{t("More icons")}</Button>
      ) : null}
    </>
  )
}
