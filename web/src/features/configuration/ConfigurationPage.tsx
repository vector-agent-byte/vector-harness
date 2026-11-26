import { useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { configurationChanged, ConfigurationError, configurationRequests, validateConfiguration } from "./api.ts"
import type { Configuration, ConfigurationFields, ConfigurationValues } from "./api.ts"
import SkillsTab from "./SkillsTab.tsx"
import "./ConfigurationPage.css"

type Tab = "connection" | "skills"

type Props = {
  onSaved: (configuration: Configuration) => void
  onDirtyChange: (dirty: boolean) => void
  onSavingChange: (saving: boolean) => void
}

export default function ConfigurationPage({ onSaved, onDirtyChange, onSavingChange }: Props) {
  const [tab, setTab] = useState<Tab>("connection")
  const [saved, setSaved] = useState<Configuration | null>(null)
  const [draft, setDraft] = useState<Configuration | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const [error, setError] = useState("")
  const [success, setSuccess] = useState(false)
  const [fields, setFields] = useState<ConfigurationFields>({})
  const formRef = useRef<HTMLFormElement>(null)
  const dirty = saved !== null && draft !== null && configurationChanged(saved, draft)

  useEffect(() => {
    let active = true
    void configurationRequests.load().then(configuration => {
      if (!active) return
      setSaved(configuration)
      setDraft(configuration)
    }).catch((failure: unknown) => {
      if (active) setError(failure instanceof Error ? failure.message : "无法读取配置，请重试。")
    }).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [attempt])

  useEffect(() => {
    onDirtyChange(dirty)
    return () => onDirtyChange(false)
  }, [dirty, onDirtyChange])

  useEffect(() => {
    onSavingChange(saving)
    return () => onSavingChange(false)
  }, [saving, onSavingChange])

  useEffect(() => {
    if (!dirty && !saving) return
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ""
    }
    window.addEventListener("beforeunload", beforeUnload)
    return () => window.removeEventListener("beforeunload", beforeUnload)
  }, [dirty, saving])

  useEffect(() => {
    if (error) formRef.current?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus()
  }, [error])

  function update<Field extends keyof ConfigurationValues>(field: Field, value: ConfigurationValues[Field]) {
    setDraft(current => current ? { ...current, [field]: value } : null)
    setFields(current => ({ ...current, [field]: undefined }))
    setError("")
    setSuccess(false)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!draft || saving) return
    const invalid = validateConfiguration(draft)
    setFields(invalid)
    setSuccess(false)
    if (Object.keys(invalid).length) {
      setError("请检查标记的配置项。")
      return
    }
    setSaving(true)
    setError("")
    try {
      const configuration = await configurationRequests.save(draft)
      setSaved(configuration)
      setDraft(configuration)
      setRevealed(false)
      setSuccess(true)
      onSaved(configuration)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "保存失败，请重试。")
      if (failure instanceof ConfigurationError) setFields(failure.fields)
    } finally {
      setSaving(false)
    }
  }

  return <main className="configuration-page" aria-labelledby="configuration-title">
    <div className="configuration-content">
      <header className="configuration-header">
        <span className="configuration-eyebrow">工作空间设置</span>
        <h1 id="configuration-title">配置</h1>
      </header>
      <nav className="configuration-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "connection"}
          className={`configuration-tab${tab === "connection" ? " is-active" : ""}`}
          onClick={() => setTab("connection")}>连接设置</button>
        <button type="button" role="tab" aria-selected={tab === "skills"}
          className={`configuration-tab${tab === "skills" ? " is-active" : ""}`}
          onClick={() => setTab("skills")}>技能管理</button>
      </nav>
      {tab === "skills" ? <SkillsTab /> : <>
        {loading ? <div className="configuration-notice" role="status">正在读取当前配置…</div> : null}
        {error ? <div className="configuration-error" role="alert">{error}{!draft && !loading ? <button type="button" onClick={() => { setLoading(true); setError(""); setAttempt(value => value + 1) }}>重新加载</button> : null}</div> : null}
        {draft && !loading ? <form ref={formRef} onSubmit={event => void submit(event)} noValidate aria-busy={saving}>
          <fieldset className="configuration-card" disabled={saving}>
            <legend>模型连接</legend>
            <p className="configuration-section-note">使用兼容 OpenAI 的接口。密钥仅用于本机服务，不保存在浏览器存储中。</p>
            <div className="configuration-field">
              <label htmlFor="config-api-key">API Key</label>
              <div className="configuration-secret">
                <input id="config-api-key" name="api_key" type={revealed ? "text" : "password"} value={draft.api_key} onChange={event => update("api_key", event.target.value)} autoComplete="new-password" spellCheck={false} required aria-invalid={Boolean(fields.api_key)} aria-describedby={fields.api_key ? "config-api-key-error" : undefined} />
                <button type="button" aria-label={revealed ? "隐藏 API Key" : "显示 API Key"} aria-pressed={revealed} onClick={() => setRevealed(value => !value)}>{revealed ? "隐藏" : "显示"}</button>
              </div>
              {fields.api_key ? <span className="configuration-field-error" id="config-api-key-error">{fields.api_key}</span> : null}
            </div>
            {([
              ["base_url", "接口地址", "https://api.example.com/v1", "填写 API 基础地址，无需添加 /chat/completions。"],
              ["model", "模型名称", "输入服务商提供的模型标识", "使用接口支持的准确模型名称。"],
            ] as const).map(([field, label, placeholder, hint]) => <div className="configuration-field" key={field}>
              <label htmlFor={`config-${field}`}>{label}</label>
              <input id={`config-${field}`} name={field} type={field === "base_url" ? "url" : "text"} value={draft[field]} placeholder={placeholder} onChange={event => update(field, event.target.value)} autoComplete="off" spellCheck={false} required aria-invalid={Boolean(fields[field])} aria-describedby={`config-${field}-hint${fields[field] ? ` config-${field}-error` : ""}`} />
              <span className="configuration-hint" id={`config-${field}-hint`}>{hint}</span>
              {fields[field] ? <span className="configuration-field-error" id={`config-${field}-error`}>{fields[field]}</span> : null}
            </div>)}
          </fieldset>
          <fieldset className="configuration-card" disabled={saving}>
            <legend>运行设置</legend>
            <div className="configuration-field">
              <label htmlFor="config-workdir">工作目录</label>
              <input id="config-workdir" name="workdir" value={draft.workdir} onChange={event => update("workdir", event.target.value)} autoComplete="off" spellCheck={false} required aria-invalid={Boolean(fields.workdir)} aria-describedby={`config-workdir-hint${fields.workdir ? " config-workdir-error" : ""}`} />
              <span className="configuration-hint" id="config-workdir-hint">智能体读写文件与执行命令的目录。相对路径以配置文件所在目录为基准，不迁移历史会话。</span>
              {fields.workdir ? <span className="configuration-field-error" id="config-workdir-error">{fields.workdir}</span> : null}
            </div>
            <label className="configuration-toggle" htmlFor="config-log">
              <span><strong>记录模型消息日志</strong><small id="config-log-hint">记录完整模型请求和响应，可能包含敏感对话内容，仅建议排查问题时开启。</small></span>
              <input id="config-log" name="log_llm_messages" type="checkbox" role="switch" checked={draft.log_llm_messages} onChange={event => update("log_llm_messages", event.target.checked)} aria-describedby="config-log-hint" />
            </label>
            {fields.log_llm_messages ? <span className="configuration-field-error">{fields.log_llm_messages}</span> : null}
          </fieldset>
          <div className="configuration-file"><span>配置文件</span><code>{draft.config_path}</code><small>仅更新页面中的配置项，其他配置与注释保持不变。</small></div>
          <div className="configuration-notice">新配置用于下一次发送和新任务；正在执行的任务继续使用原配置。</div>
          {success ? <div className="configuration-success" role="status">配置已保存并生效。</div> : null}
          <footer className="configuration-actions">
            <span>{saving ? "正在保存…" : dirty ? "有未保存的修改" : "当前配置已同步"}</span>
            <button type="button" disabled={!dirty || saving} onClick={() => { setDraft(saved); setFields({}); setError(""); setSuccess(false); setRevealed(false) }}>撤销修改</button>
            <button type="submit" className="configuration-save" disabled={saving}>{saving ? "保存中…" : "保存并生效"}</button>
          </footer>
        </form> : null}
      </>}
    </div>
  </main>
}
