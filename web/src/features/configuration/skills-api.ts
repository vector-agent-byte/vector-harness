export type Skill = {
  name: string
  description: string
  enabled: boolean
}

export type SkillDetail = Skill & { body: string }

export type ImportedSkill = { name: string; description: string }

export type ImportResult = { skills: ImportedSkill[]; count: number }

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...init })
  const body: unknown = await response.json()
  if (!response.ok) {
    const record = body as Record<string, unknown>
    throw new Error(typeof record.message === "string" ? record.message : "请求失败，请重试。")
  }
  return body as T
}

const json = (data: unknown) => ({
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
})

export type SkillsListResult = { skills: Skill[]; dir: string }

export const skillsApi = {
  list: () => req<SkillsListResult>("/api/configuration/skills"),
  get: (name: string) => req<SkillDetail>(`/api/skills/${encodeURIComponent(name)}`),
  create: (data: { name: string; description: string; body: string }) =>
    req<SkillDetail>("/api/skills", { method: "POST", ...json(data) }),
  update: (name: string, data: { description?: string; body?: string }) =>
    req<SkillDetail>(`/api/skills/${encodeURIComponent(name)}`, { method: "POST", ...json(data) }),
  toggle: (name: string, enabled: boolean) =>
    req<Skill>(`/api/skills/${encodeURIComponent(name)}/toggle`, { method: "POST", ...json({ enabled }) }),
  delete: (name: string) =>
    req<{ ok: boolean }>(`/api/skills/${encodeURIComponent(name)}`, { method: "DELETE" }),
  importFromUrl: (url: string) =>
    req<ImportResult>("/api/skills/import/url", { method: "POST", ...json({ url }) }),
  importFromZip: (file: File) =>
    req<ImportResult>("/api/skills/import/zip", {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: file,
    }),
}
