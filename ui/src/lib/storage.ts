export function trySetStorageItem(storage: "localStorage" | "sessionStorage", key: string, value: string) {
  try {
    window[storage].setItem(key, value)
  } catch (error) {
    if (!(error instanceof DOMException)) throw error
  }
}
