import { useEffect, useRef, useState } from "react"
import type { FormEvent } from "react"
import { configurationChanged, ConfigurationError, configurationRequests, validateConfiguration, VISIBILITY_FIELDS } from "./api.ts"
import type { Configuration, ConfigurationFields, ConfigurationValues } from "./api.ts"
import { VISIBILITY_ITEMS } from "../../appViews.ts"
import "./ConfigurationPage.css"

type Tab = "connection" | "fallback" | "runtime" | "personalize"

const TABS: { id: Tab; label: string }[] = [
  { id: "connection", label: "模型连接" },
  { id: "fallback", label: "备用模型" },
  { id: "runtime", label: "运行设置" },
  { id: "personalize", label: "个性化" },
]

type Props = {
  onSaved: (configuration: Configuration) => void
  onDirtyChange: (dirty: boolean) => void
  onSavingChange: (saving: boolean) => void
}

function tabFor(fields: ConfigurationFields): Tab | null {
  const keys = Object.keys(fields)
  if (!keys.length) return null
  if (keys.some(key => key.startsWith("fallback_"))) return "fallback"
  if (keys.some(key => key === "brand_name" || key === "home_title" || key === "home_intro")) return "personalize"
  if (keys.some(key => key === "workdir" || key === "log_llm_messages" || key.startsWith("visibility_"))) return "runtime"
  return "connection"
}

export default function ConfigurationPage({ onSaved, onDirtyChange, onSavingChange }: Props) {
  const [tab, setTab] = useState<Tab>("connection")
  const [saved, setSaved] = useState<Configuration | null>(null)
  const [draft, setDraft] = useState<Configuration | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const [fallbackRevealed, setFallbackRevealed] = useState(false)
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
  }, [error, tab])

  function update<Field extends keyof ConfigurationValues>(field: Field, value: ConfigurationValues[Field]) {
    setDraft(current => current ? { ...current, [field]: value } : null)
    setFields(current => ({ ...current, [field]: undefined }))
    setError("")
    setSuccess(false)
  }

  function focusInvalid(invalid: ConfigurationFields) {
    const target = tabFor(invalid)
    if (target) setTab(target)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!draft || saving) return
    const invalid = validateConfiguration(draft)
    setFields(invalid)
    setSuccess(false)
    if (Object.keys(invalid).length) {
      setError("请检查标记的配置项。")
      focusInvalid(invalid)
      return
    }
    setSaving(true)
    setError("")
    try {
      const configuration = await configurationRequests.save(draft)
      setSaved(configuration)
      setDraft(configuration)
      setRevealed(false)
      setFallbackRevealed(false)
      setSuccess(true)
      onSaved(configuration)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "保存失败，请重试。")
      if (failure instanceof ConfigurationError) {
        setFields(failure.fields)
        focusInvalid(failure.fields)
      }
    } finally {
      setSaving(false)
    }
  }

  function reset() {
    setDraft(saved)
    setFields({})
    setError("")
    setSuccess(false)
    setRevealed(false)
    setFallbackRevealed(false)
  }

  function secretField(field: "api_key" | "fallback_api_key", shown: boolean, toggle: () => void) {
    const id = field === "api_key" ? "config-api-key" : "config-fallback-api-key"
    const label = field === "api_key" ? "API Key" : "备用 API Key"
    return <div className="configuration-field">
      <label htmlFor={id}>{label}</label>
      <div className="configuration-secret">
        <input id={id} name={field} type={shown ? "text" : "password"} value={draft![field]}
          onChange={event => update(field, event.target.value)} autoComplete="new-password" spellCheck={false}
          required={field === "api_key"} aria-invalid={Boolean(fields[field])}
          aria-describedby={fields[field] ? `${id}-error` : undefined} />
        <button type="button" aria-label={shown ? `隐藏${label}` : `显示${label}`} aria-pressed={shown}
          onClick={toggle}>{shown ? "隐藏" : "显示"}</button>
      </div>
      {fields[field] ? <span className="configuration-field-error" id={`${id}-error`}>{fields[field]}</span> : null}
    </div>
  }

  const connectionFields = ([
    ["base_url", "接口地址", "https://api.example.com/v1", "填写 API 基础地址，无需添加 /chat/completions。"],
    ["model", "模型名称", "输入服务商提供的模型标识", "使用接口支持的准确模型名称。"],
  ] as const).map(([field, label, placeholder, hint]) => <div className="configuration-field" key={field}>
    <label htmlFor={`config-${field}`}>{label}</label>
    <input id={`config-${field}`} name={field} type={field === "base_url" ? "url" : "text"} value={draft?.[field] ?? ""}
      placeholder={placeholder} onChange={event => update(field, event.target.value)} autoComplete="off"
      spellCheck={false} required aria-invalid={Boolean(fields[field])}
      aria-describedby={`config-${field}-hint${fields[field] ? ` config-${field}-error` : ""}`} />
    <span className="configuration-hint" id={`config-${field}-hint`}>{hint}</span>
    {fields[field] ? <span className="configuration-field-error" id={`config-${field}-error`}>{fields[field]}</span> : null}
  </div>)

  const fallbackFields = ([
    ["fallback_base_url", "备用接口地址", "https://api.example.com/v1", "主模型连续失败 3 次后自动切换到备用模型；三项需同时填写，全部留空则关闭。"],
    ["fallback_model", "备用模型名称", "例如 deepseek-v4-flash", "使用备用服务商支持的准确模型名称。"],
  ] as const).map(([field, label, placeholder, hint]) => <div className="configuration-field" key={field}>
    <label htmlFor={`config-${field}`}>{label}</label>
    <input id={`config-${field}`} name={field} type={field === "fallback_base_url" ? "url" : "text"}
      value={draft?.[field] ?? ""} placeholder={placeholder} onChange={event => update(field, event.target.value)}
      autoComplete="off" spellCheck={false} aria-invalid={Boolean(fields[field])}
      aria-describedby={`config-${field}-hint${fields[field] ? ` config-${field}-error` : ""}`} />
    <span className="configuration-hint" id={`config-${field}-hint`}>{hint}</span>
    {fields[field] ? <span className="configuration-field-error" id={`config-${field}-error`}>{fields[field]}</span> : null}
  </div>)

  return <main className="configuration-page" aria-labelledby="configuration-title">
    <div className="configuration-content">
      <header className="configuration-header">
        <span className="configuration-eyebrow">工作空间设置</span>
        <h1 id="configuration-title">配置</h1>
      </header>
      <nav className="configuration-tabs" role="tablist">
        {TABS.map(item => <button key={item.id} type="button" role="tab" aria-selected={tab === item.id}
          className={`configuration-tab${tab === item.id ? " is-active" : ""}`}
          onClick={() => setTab(item.id)}>{item.label}</button>)}
      </nav>
      {loading ? <div className="configuration-notice" role="status">正在读取当前配置…</div> : null}
      {error ? <div className="configuration-error" role="alert">{error}{!draft && !loading ? <button type="button" onClick={() => { setLoading(true); setError(""); setAttempt(value => value + 1) }}>重新加载</button> : null}</div> : null}
      {draft && !loading ? <form ref={formRef} onSubmit={event => void submit(event)} noValidate aria-busy={saving}>
        {tab === "connection" ? <fieldset className="configuration-card" disabled={saving}>
          <legend>模型连接</legend>
          <p className="configuration-section-note">使用兼容 OpenAI 的接口。密钥仅用于本机服务，不保存在浏览器存储中。</p>
          {secretField("api_key", revealed, () => setRevealed(value => !value))}
          {connectionFields}
        </fieldset> : null}
        {tab === "fallback" ? <fieldset className="configuration-card" disabled={saving}>
          <legend>备用模型</legend>
          <p className="configuration-section-note">主模型连续失败 3 次后自动切换到备用模型。三项同时填写才生效，全部留空表示关闭；环境变量 VECTOR_FALLBACK_* 优先于此处配置。</p>
          {secretField("fallback_api_key", fallbackRevealed, () => setFallbackRevealed(value => !value))}
          {fallbackFields}
        </fieldset> : null}
        {tab === "runtime" ? <fieldset className="configuration-card" disabled={saving}>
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
          <div className="configuration-visibility">
            <strong className="configuration-visibility-title">页面展示</strong>
            <p className="configuration-hint">关闭并保存后，对应入口会从左侧栏和首页隐藏。设置写入 config.toml，刷新后仍然生效；关闭配置入口后需手动编辑 config.toml 才能恢复。</p>
            {VISIBILITY_ITEMS.map(item => <label className="configuration-toggle configuration-visibility-item" key={item.id} htmlFor={`config-visibility-${item.id}`}>
              <span><strong>{item.title}</strong><small>{item.description}</small></span>
              <input id={`config-visibility-${item.id}`} name={VISIBILITY_FIELDS[item.id]} type="checkbox" role="switch" checked={draft[VISIBILITY_FIELDS[item.id]]} onChange={event => update(VISIBILITY_FIELDS[item.id], event.target.checked)} />
            </label>)}
          </div>
        </fieldset> : null}
        {tab === "personalize" ? <fieldset className="configuration-card" disabled={saving}>
          <legend>个性化</legend>
          <p className="configuration-section-note">自定义工作区名称与首页文案。换行会保留为首页标题和简介的换行位置。</p>
          <div className="configuration-field">
            <label htmlFor="config-brand-name">应用名称</label>
            <input id="config-brand-name" name="brand_name" value={draft.brand_name} maxLength={40}
              onChange={event => update("brand_name", event.target.value)} autoComplete="off" spellCheck={false}
              required aria-invalid={Boolean(fields.brand_name)}
              aria-describedby={`config-brand-name-hint${fields.brand_name ? " config-brand-name-error" : ""}`} />
            <span className="configuration-hint" id="config-brand-name-hint">显示在首页顶部导航，也会用作浏览器标签页标题。</span>
            {fields.brand_name ? <span className="configuration-field-error" id="config-brand-name-error">{fields.brand_name}</span> : null}
          </div>
          <div className="configuration-field">
            <label htmlFor="config-home-title">首页标题</label>
            <textarea id="config-home-title" name="home_title" rows={2} value={draft.home_title} maxLength={80}
              onChange={event => update("home_title", event.target.value)} spellCheck={false}
              required aria-invalid={Boolean(fields.home_title)}
              aria-describedby={`config-home-title-hint${fields.home_title ? " config-home-title-error" : ""}`} />
            <span className="configuration-hint" id="config-home-title-hint">首页左侧的大标题，按换行分行显示。</span>
            {fields.home_title ? <span className="configuration-field-error" id="config-home-title-error">{fields.home_title}</span> : null}
          </div>
          <div className="configuration-field">
            <label htmlFor="config-home-intro">首页简介</label>
            <textarea id="config-home-intro" name="home_intro" rows={3} value={draft.home_intro} maxLength={200}
              onChange={event => update("home_intro", event.target.value)} spellCheck={false}
              required aria-invalid={Boolean(fields.home_intro)}
              aria-describedby={`config-home-intro-hint${fields.home_intro ? " config-home-intro-error" : ""}`} />
            <span className="configuration-hint" id="config-home-intro-hint">首页标题下方的说明文字，按换行分行显示。</span>
            {fields.home_intro ? <span className="configuration-field-error" id="config-home-intro-error">{fields.home_intro}</span> : null}
          </div>
        </fieldset> : null}
        <div className="configuration-file"><span>配置文件</span><code>{draft.config_path}</code><small>仅更新页面中的配置项，其他配置与注释保持不变。</small></div>
        <div className="configuration-notice">新配置用于下一次发送和新任务；正在执行的任务继续使用原配置。</div>
        {success ? <div className="configuration-success" role="status">配置已保存并生效。</div> : null}
        <footer className="configuration-actions">
          <span>{saving ? "正在保存…" : dirty ? "有未保存的修改" : "当前配置已同步"}</span>
          <button type="button" disabled={!dirty || saving} onClick={reset}>撤销修改</button>
          <button type="submit" className="configuration-save" disabled={saving}>{saving ? "保存中…" : "保存并生效"}</button>
        </footer>
      </form> : null}
    </div>
  </main>
}
