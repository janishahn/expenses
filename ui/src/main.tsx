import { language } from "./i18n/messages"
import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { BrowserRouter } from "react-router-dom"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { IconContext } from "@phosphor-icons/react/dist/lib/context"
import "./index.css"
import "./theme/tokens.css"
import App from "./App"
import { initThemeRuntime } from "./theme/runtime"
import { ApiError } from "./app/api"
import { syncDataAcrossTabs } from "./app/transactions"

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 20 * 60_000,
      // A client error answers the same on a retry.
      retry: (failureCount, error) => !(error instanceof ApiError && error.status < 500) && failureCount < 1,
      // Focus alone does not refetch; returning to a hidden tab does, below.
      refetchOnWindowFocus: false,
      placeholderData: (previousData: unknown) => previousData,
    },
  },
})

document.documentElement.lang = language
initThemeRuntime()
syncDataAcrossTabs(queryClient)

// A tab shown again, or a page restored from the back-forward cache, refreshes what it
// shows once that is older than the stale time.
const refreshStaleData = () => void queryClient.refetchQueries({ type: "active", stale: true })
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refreshStaleData()
})
window.addEventListener("pageshow", (event) => {
  if (event.persisted) refreshStaleData()
})

// Bottom sheets sit on the visible viewport, so an open on-screen keyboard does not cover them.
const visualViewport = window.visualViewport
if (visualViewport) {
  const syncViewport = () => {
    const style = document.documentElement.style
    style.setProperty("--kb", `${Math.max(0, window.innerHeight - visualViewport.height - visualViewport.offsetTop)}px`)
    style.setProperty("--vvh", `${visualViewport.height}px`)
  }
  visualViewport.addEventListener("resize", syncViewport)
  visualViewport.addEventListener("scroll", syncViewport)
  syncViewport()
}

const root = document.getElementById("root")
if (!root) throw new Error("index.html has no #root element.")

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <IconContext.Provider value={{ weight: "regular" }}>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </IconContext.Provider>
    </QueryClientProvider>
  </StrictMode>
)
