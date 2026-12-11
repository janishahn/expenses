import { createContext, useContext } from "react"

export type FrameSidebar = {
  element: HTMLElement | null
  setOverridden: (overridden: boolean) => void
}

export const FrameSidebarContext = createContext<FrameSidebar>({ element: null, setOverridden: () => {} })

export function useFrameSidebar(): FrameSidebar {
  return useContext(FrameSidebarContext)
}
