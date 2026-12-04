export type Branding = {name: string; title: string; intro: string}

export const DEFAULT_BRANDING: Branding = {
    name: "Vector Harness",
    title: "从一个想法，\n开始下一步。",
    intro: "对话协作、深入研究、自动建模。\n选择适合的工作方式，让任务在这里向前推进。",
}

const BRANDING_CACHE_KEY = "vh-branding"

export function parseBranding(value: unknown): Branding | null {
    if (!value || typeof value !== "object") return null
    const {name, title, intro} = value as Record<string, unknown>
    if (typeof name !== "string" || typeof title !== "string" || typeof intro !== "string") return null
    if (!name.trim() || !title.trim() || !intro.trim()) return null
    return {name, title, intro}
}

export function loadBrandingCache(): Branding {
    try {
        const stored: unknown = JSON.parse(localStorage.getItem(BRANDING_CACHE_KEY) ?? "null")
        return parseBranding(stored) ?? DEFAULT_BRANDING
    } catch {
        return DEFAULT_BRANDING
    }
}

export function saveBrandingCache(branding: Branding) {
    try {
        localStorage.setItem(BRANDING_CACHE_KEY, JSON.stringify(branding))
    } catch {
        // 仅用于首屏避免闪烁，写入失败时仍以配置接口为准。
    }
}
