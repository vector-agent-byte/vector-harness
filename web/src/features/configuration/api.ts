export type ConfigurationValues = {
  api_key: string
  base_url: string
  model: string
  workdir: string
  log_llm_messages: boolean
}

export type Configuration = ConfigurationValues & { config_path: string }
export type ConfigurationFields = Partial<Record<keyof ConfigurationValues, string>>

const editableFields = ["api_key", "base_url", "model", "workdir", "log_llm_messages"] as const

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

export function validateConfiguration(values: ConfigurationValues): ConfigurationFields {
  const errors: ConfigurationFields = {}
  for (const [field, label] of [["api_key", "API Key"], ["model", "模型名称"], ["workdir", "工作目录"]] as const) {
    if (!values[field].trim()) errors[field] = `请输入${label}。`
  }
  try {
    const url = new URL(values.base_url.trim())
    if (!["http:", "https:"].includes(url.protocol) || !url.hostname || url.username || url.password || url.search || url.hash || /\s/.test(values.base_url.trim())) throw new Error()
  } catch {
    errors.base_url = "请输入有效的 HTTP 或 HTTPS 接口地址。"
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
      if (["config_path", "api_key", "base_url", "model", "workdir"].some(field => typeof record[field] !== "string") || typeof record.log_llm_messages !== "boolean") {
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
