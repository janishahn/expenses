import { t } from "../i18n/messages"
import { ArrowsDownUpIcon } from "@phosphor-icons/react/ArrowsDownUp"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { ChartBarIcon } from "@phosphor-icons/react/ChartBar"
import { ChatsIcon } from "@phosphor-icons/react/Chats"
import { CpuIcon } from "@phosphor-icons/react/Cpu"
import { FileMagnifyingGlassIcon } from "@phosphor-icons/react/FileMagnifyingGlass"
import { InfoIcon } from "@phosphor-icons/react/Info"
import { PaletteIcon } from "@phosphor-icons/react/Palette"
import { PulseIcon } from "@phosphor-icons/react/Pulse"
import { ScalesIcon } from "@phosphor-icons/react/Scales"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { SquaresFourIcon } from "@phosphor-icons/react/SquaresFour"
import { UserIcon } from "@phosphor-icons/react/User"
import { WrenchIcon } from "@phosphor-icons/react/Wrench"
import { useAuth, useModules } from "../app/auth"
import type { SettingsGroup } from "../components/ui/SettingsShell"

export type SettingsSectionKey = "account" | "appearance" | "modules" | "categorization" | "assistant" | "snapshots" | "depots" | "data"
export type AdminSectionKey = "health" | "maintenance" | "ai" | "usage" | "logs" | "system"

export const SETTINGS_SECTIONS: SettingsSectionKey[] = ["account", "appearance", "modules", "categorization", "assistant", "snapshots", "depots", "data"]
export const ADMIN_SECTIONS: AdminSectionKey[] = ["health", "maintenance", "ai", "usage", "logs", "system"]

export function adminSectionOf(path: string): AdminSectionKey {
  const segment = path.split(/[/?#]/)[2] ?? ""
  if (segment === "import") return "maintenance"
  return ADMIN_SECTIONS.includes(segment as AdminSectionKey) ? (segment as AdminSectionKey) : "health"
}

export function settingsSectionAt({ pathname, search }: { pathname: string; search: string }): string {
  if (pathname.startsWith("/settings")) return pathname.split("/")[2] || "account"
  return adminSectionOf(pathname === "/admin/elevate" ? (new URLSearchParams(search).get("redirect") ?? "/admin") : pathname)
}

export function useSettingsGroups(): SettingsGroup[] {
  const { user, aiFeatures } = useAuth()
  const modules = useModules()
  const groups: SettingsGroup[] = [
    {
      sections: [
        { key: "account", label: t("Account"), icon: UserIcon, to: "/settings/account" },
        { key: "appearance", label: t("Appearance"), icon: PaletteIcon, to: "/settings/appearance" },
        { key: "modules", label: t("Modules"), icon: SquaresFourIcon, to: "/settings/modules" },
      ],
    },
    {
      label: t("Data"),
      sections: [
        ...(modules.expenses
          ? [{ key: "categorization" as const, label: t("Categorization"), icon: ShapesIcon, to: "/settings/categorization" }]
          : []),
        ...(modules.expenses && aiFeatures.includes("spending_chat")
          ? [{ key: "assistant" as const, label: t("Assistant"), icon: ChatsIcon, to: "/settings/assistant" }]
          : []),
        ...(modules.expenses
          ? [{ key: "snapshots" as const, label: t("Balance snapshots"), icon: ScalesIcon, to: "/settings/snapshots" }]
          : []),
        ...(modules.portfolio ? [{ key: "depots" as const, label: t("Depots"), icon: BankIcon, to: "/settings/depots" }] : []),
        { key: "data", label: t("Import and export"), icon: ArrowsDownUpIcon, to: "/settings/data" },
      ],
    },
  ]
  if (user?.is_admin) {
    groups.push({
      label: t("Server"),
      sections: [
        { key: "health", label: t("Health"), icon: PulseIcon, to: "/admin" },
        { key: "maintenance", label: t("Maintenance"), icon: WrenchIcon, to: "/admin/maintenance" },
        { key: "ai", label: t("AI"), icon: CpuIcon, to: "/admin/ai" },
        { key: "usage", label: t("AI usage"), icon: ChartBarIcon, to: "/admin/usage" },
        { key: "logs", label: t("Logs"), icon: FileMagnifyingGlassIcon, to: "/admin/logs" },
        { key: "system", label: t("System"), icon: InfoIcon, to: "/admin/system" },
      ],
    })
  }
  return groups
}
