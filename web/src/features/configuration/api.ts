export type ConfigurationValues = {
  api_key: string
  base_url: string
  model: string
  fallback_api_key: string
  fallback_base_url: string
  fallback_model: string
  workdir: string
  log_llm_messages: boolean
  visibility_agent: boolean
  visibility_deepresearch: boolean
  visibility_modeling: boolean
  visibility_configuration: boolean
  brand_name: string
  home_title: string
  home_intro: string
}

export type Configuration = ConfigurationValues & { config_path: string }
export type ConfigurationFields = Partial<Record<keyof ConfigurationValues, string>>

export const VISIBILITY_FIELDS = {
  agent: "visibility_agent",
  deepresearch: "visibility_deepresearch",
  modeling: "visibility_modeling",
  configuration: "visibility_configuration",
} as const

const editableFields = [
  "api_key", "base_url", "model",
  "fallback_api_key", "fallback_base_url", "fallback_model",
  "workdir", "log_llm_messages",
  "visibility_agent", "visibility_deepresearch", "visibility_modeling", "visibility_configuration",
  "brand_name", "home_title", "home_intro",
] as const

const stringFields = [
  "config_path", "api_key", "base_url", "model",
  "fallback_api_key", "fallback_base_url", "fallback_model", "workdir",
  "brand_name", "home_title", "home_intro",
] as const

const booleanFields = [
  "log_llm_messages",
  "visibility_agent", "visibility_deepresearch", "visibility_modeling", "visibility_configuration",
] as const

const fallbackFields = ["fallback_api_key", "fallback_base_url", "fallback_model"] as const

export class ConfigurationError extends Error {
  fields: ConfigurationFields

  constructor(message: string, fields: ConfigurationFields = {}) {
    super(message)
    this.name = "ConfigurationError"
    this.fields = fields
  }
}

export function configurationChanged(saved: ConfigurationValues, draft: ConfigurationValues): boolean {
  return editableFields.some(field => saved[field] !== draft[field])
}

function validUrl(value: string): boolean {
  try {
    const url = new URL(value.trim())
    return ["http:", "https:"].includes(url.protocol) && Boolean(url.hostname)
      && !url.username && !url.password && !url.search && !url.hash && !/\s/.test(value.trim())
  } catch {
    return false
  }
}

export function validateConfiguration(values: ConfigurationValues): ConfigurationFields {
  const errors: ConfigurationFields = {}
  for (const [field, label] of [["api_key", "API Key"], ["model", "模型名称"], ["workdir", "工作目录"]] as const) {
    if (!values[field].trim()) errors[field] = `请输入${label}。`
  }
  for (const [field, label, limit] of [
    ["brand_name", "应用名称", 40], ["home_title", "首页标题", 80], ["home_intro", "首页简介", 200],
  ] as const) {
    const value = values[field].trim()
    if (!value) errors[field] = `请输入${label}。`
    else if (value.length > limit) errors[field] = `${label}不能超过 ${limit} 个字符。`
  }
  if (!validUrl(values.base_url)) errors.base_url = "请输入有效的 HTTP 或 HTTPS 接口地址。"
  const fallback = fallbackFields.map(field => values[field].trim())
  if (fallback.some(Boolean) && !fallback.every(Boolean)) {
    for (const [index, field] of fallbackFields.entries()) {
      if (!fallback[index]) errors[field] = "备用模型需要三项同时填写，或全部留空以关闭。"
    }
  }
  if (fallback[1] && !validUrl(values.fallback_base_url)) {
    errors.fallback_base_url = "请输入有效的 HTTP 或 HTTPS 接口地址。"
  }
  return errors
}

export function configurationApi(transport: typeof fetch = fetch) {
  async function request(init: RequestInit): Promise<Configuration> {
    try {
      const response = await transport("/api/configuration", { cache: "no-store", ...init })
      const body: unknown = await response.json()
      if (!body || typeof body !== "object") throw new ConfigurationError("配置响应无效，请重试。")
      const record = body as Record<string, unknown>
      if (!response.ok) {
        const fields: ConfigurationFields = {}
        if (record.fields && typeof record.fields === "object") {
          for (const field of editableFields) {
            const message = (record.fields as Record<string, unknown>)[field]
            if (typeof message === "string") fields[field] = message
          }
        }
        throw new ConfigurationError(typeof record.message === "string" ? record.message : "配置请求失败，请重试。", fields)
      }
      if (stringFields.some(field => typeof record[field] !== "string")
        || booleanFields.some(field => typeof record[field] !== "boolean")) {
        throw new ConfigurationError("配置响应不完整，请重试。")
      }
      return record as Configuration
    } catch (error) {
      if (error instanceof ConfigurationError) throw error
      throw new ConfigurationError("无法连接配置服务，请检查连接后重试。")
    }
  }

  return {
    load: () => request({ method: "GET" }),
    save: (values: ConfigurationValues) => request({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(editableFields.map(field => [field, values[field]]))),
    }),
  }
}

export const configurationRequests = configurationApi()
