import React, { useEffect, useRef, useState } from "react"
import { skillsApi } from "./skills-api.ts"
import type { ImportedSkill, Skill, SkillDetail } from "./skills-api.ts"

type FormState = { name: string; description: string; body: string }
type Mode = "list" | "create" | "edit" | "import-url" | "import-zip"

const EMPTY: FormState = { name: "", description: "", body: "" }

function IconPlus() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M8 2v12M2 8h12"/></svg>
}


function IconRefresh() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M13 2v4h-4"/><path d="M3 14v-4h4"/><path d="M13 6a6 6 0 1 1-1.5-3.5"/><path d="M3 10a6 6 0 0 0 1.5 3.5"/></svg>
}

function IconLink() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M6.5 9.5a3.5 3.5 0 0 0 5 0l2-2a3.5 3.5 0 0 0-5-5l-1 1"/><path d="M9.5 6.5a3.5 3.5 0 0 0-5 0l-2 2a3.5 3.5 0 0 0 5 5l1-1"/></svg>
}

function IconZip() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 2H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6z"/><path d="M9 2v4h4"/><path d="M8 7v2M8 11v2M7 9h2M7 13h2"/></svg>
}

export default function SkillsTab() {
  const [skills, setSkills] = useState<Skill[]>([])
  const [skillsDir, setSkillsDir] = useState("")
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [mode, setMode] = useState<Mode>("list")
  const [form, setForm] = useState<FormState>(EMPTY)
  const [editingName, setEditingName] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState("")
  const [deletingName, setDeletingName] = useState<string | null>(null)
  const [importUrl, setImportUrl] = useState("")
  const [importing, setImporting] = useState(false)
  const [importResult, setImportResult] = useState<ImportedSkill[] | null>(null)
  const [dragOver, setDragOver] = useState(false)
  const zipInputRef = useRef<HTMLInputElement>(null)

  function load() {
    setLoading(true)
    skillsApi.list().then(result => {
      setSkills(result.skills)
      if (result.dir) setSkillsDir(result.dir)
      setError("")
    }).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "加载失败，请重试。")
    }).finally(() => setLoading(false))
  }

  useEffect(() => { load() }, [])

  function startCreate() {
    setForm(EMPTY)
    setEditingName(null)
    setFormError("")
    setMode("create")
  }

  function startEdit(name: string) {
    setFormError("")
    setSubmitting(false)
    skillsApi.get(name).then((detail: SkillDetail) => {
      setForm({ name: detail.name, description: detail.description, body: detail.body })
      setEditingName(detail.name)
      setMode("edit")
    }).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "读取失败，请重试。")
    })
  }

  function cancelForm() {
    setMode("list")
    setForm(EMPTY)
    setEditingName(null)
    setFormError("")
    setImportUrl("")
    setImportResult(null)
  }

  async function submitForm(e: React.FormEvent) {
    e.preventDefault()
    if (submitting) return
    const { name, description, body } = form
    if (!name.trim()) { setFormError("技能名不能为空。"); return }
    if (!description.trim()) { setFormError("技能说明不能为空。"); return }
    setSubmitting(true)
    setFormError("")
    try {
      if (mode === "create") {
        await skillsApi.create({ name: name.trim(), description: description.trim(), body })
      } else {
        await skillsApi.update(editingName!, { description: description.trim(), body })
      }
      setMode("list")
      setForm(EMPTY)
      load()
    } catch (e: unknown) {
      setFormError(e instanceof Error ? e.message : "保存失败，请重试。")
    } finally {
      setSubmitting(false)
    }
  }

  async function toggle(skill: Skill) {
    try {
      const updated = await skillsApi.toggle(skill.name, !skill.enabled)
      setSkills(prev => prev.map(s => s.name === skill.name ? { ...s, enabled: updated.enabled } : s))
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "操作失败，请重试。")
    }
  }

  async function confirmDelete(name: string) {
    setDeletingName(name)
  }

  async function doDelete() {
    if (!deletingName) return
    try {
      await skillsApi.delete(deletingName)
      setDeletingName(null)
      load()
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "删除失败，请重试。")
      setDeletingName(null)
    }
  }

  async function submitImportUrl(e: React.FormEvent) {
    e.preventDefault()
    if (importing || !importUrl.trim()) return
    setImporting(true)
    setFormError("")
    try {
      const result = await skillsApi.importFromUrl(importUrl.trim())
      setImportResult(result.skills)
      load()
    } catch (e: unknown) {
      setFormError(e instanceof Error ? e.message : "导入失败，请重试。")
    } finally {
      setImporting(false)
    }
  }

  async function handleZipFile(file: File) {
    if (importing) return
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setFormError("请选择 .zip 格式的文件。")
      return
    }
    if (file.size > 50 * 1024 * 1024) {
      setFormError("ZIP 文件不能超过 50MB。")
      return
    }
    setImporting(true)
    setFormError("")
    try {
      const result = await skillsApi.importFromZip(file)
      setImportResult(result.skills)
      load()
    } catch (e: unknown) {
      setFormError(e instanceof Error ? e.message : "导入失败，请重试。")
    } finally {
      setImporting(false)
    }
  }

  function onDropZone(e: React.DragEvent) {
    e.preventDefault()
    setDragOver(false)
    const file = e.dataTransfer.files[0]
    if (file) void handleZipFile(file)
  }

  if (mode === "create" || mode === "edit") {
    return <div className="skills-form-wrap">
      <div className="skills-form-title">{mode === "create" ? "新建技能" : `编辑技能：${editingName}`}</div>
      {formError ? <div className="skills-form-error" role="alert">{formError}</div> : null}
      <form className="skills-form" onSubmit={e => void submitForm(e)} noValidate>
        {mode === "create" ? (
          <div className="skills-field">
            <label htmlFor="skill-name">技能名 <span className="skills-required">*</span></label>
            <input id="skill-name" value={form.name} onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
              placeholder="例：code-review" autoFocus autoComplete="off" spellCheck={false} disabled={submitting} />
            <span className="skills-hint">作为技能唯一标识，不能与已有技能重名。</span>
          </div>
        ) : null}
        <div className="skills-field">
          <label htmlFor="skill-desc">说明 <span className="skills-required">*</span></label>
          <input id="skill-desc" value={form.description} onChange={e => setForm(f => ({ ...f, description: e.target.value }))}
            placeholder="一句话说明这项技能干什么" autoFocus={mode === "edit"} autoComplete="off" spellCheck={false} disabled={submitting} />
          <span className="skills-hint">展示在技能索引里，模型根据此决定是否调用。</span>
        </div>
        <div className="skills-field">
          <label htmlFor="skill-body">正文</label>
          <textarea id="skill-body" value={form.body} onChange={e => setForm(f => ({ ...f, body: e.target.value }))}
            rows={12} placeholder="详细说明、示例、约束条件…" disabled={submitting} spellCheck={false} />
          <span className="skills-hint">模型调用 read_skill 时读取，不占用初始上下文。</span>
        </div>
        <div className="skills-form-actions">
          <button type="button" className="skills-btn" onClick={cancelForm} disabled={submitting}>取消</button>
          <button type="submit" className="skills-btn is-primary" disabled={submitting}>
            {submitting ? "保存中…" : "保存"}
          </button>
        </div>
      </form>
    </div>
  }

  if (mode === "import-url") {
    return <div className="skills-form-wrap">
      <div className="skills-form-title">从 URL 导入技能</div>
      <p className="skills-hint" style={{ marginBottom: 16 }}>
        支持直接下载 <code>.md</code> 技能文件，或包含技能的 <code>.zip</code> 压缩包。ZIP 导入会保留技能目录、脚本和资源文件。
      </p>
      {formError ? <div className="skills-form-error" role="alert">{formError}</div> : null}
      {importResult ? (
        <div className="skills-import-result">
          <div className="skills-import-result-title">
            成功导入 {importResult.length} 个技能
          </div>
          {importResult.length > 0 ? (
            <ul className="skills-import-result-list">
              {importResult.map(s => (
                <li key={s.name}><strong>{s.name}</strong> — {s.description}</li>
              ))}
            </ul>
          ) : null}
          <div className="skills-form-actions" style={{ marginTop: 12 }}>
            <button type="button" className="skills-btn" onClick={cancelForm}>返回列表</button>
            <button type="button" className="skills-btn is-primary" onClick={() => { setImportResult(null); setImportUrl(""); setFormError("") }}>
              继续导入
            </button>
          </div>
        </div>
      ) : (
        <form className="skills-form" onSubmit={e => void submitImportUrl(e)} noValidate>
          <div className="skills-field">
            <label htmlFor="import-url">下载地址</label>
            <input
              id="import-url"
              type="url"
              value={importUrl}
              onChange={e => setImportUrl(e.target.value)}
              placeholder="https://example.com/skill.md 或 skill-pack.zip"
              autoFocus
              autoComplete="off"
              spellCheck={false}
              disabled={importing}
            />
          </div>
          <div className="skills-form-actions">
            <button type="button" className="skills-btn" onClick={cancelForm} disabled={importing}>取消</button>
            <button type="submit" className="skills-btn is-primary" disabled={importing || !importUrl.trim()}>
              {importing ? "下载中…" : "下载并导入"}
            </button>
          </div>
        </form>
      )}
    </div>
  }

  if (mode === "import-zip") {
    return <div className="skills-form-wrap">
      <div className="skills-form-title">上传 ZIP 安装技能</div>
      <p className="skills-hint" style={{ marginBottom: 16 }}>
        自动识别压缩包中的技能，并保留所在目录、脚本和资源文件。没有外层目录时按技能名创建目录。压缩包及解压后的文件总大小均不能超过 50MB。
      </p>
      {formError ? <div className="skills-form-error" role="alert">{formError}</div> : null}
      {importResult ? (
        <div className="skills-import-result">
          <div className="skills-import-result-title">
            成功导入 {importResult.length} 个技能
          </div>
          {importResult.length > 0 ? (
            <ul className="skills-import-result-list">
              {importResult.map(s => (
                <li key={s.name}><strong>{s.name}</strong> — {s.description}</li>
              ))}
            </ul>
          ) : null}
          <div className="skills-form-actions" style={{ marginTop: 12 }}>
            <button type="button" className="skills-btn" onClick={cancelForm}>返回列表</button>
            <button type="button" className="skills-btn is-primary" onClick={() => { setImportResult(null); setFormError("") }}>
              继续上传
            </button>
          </div>
        </div>
      ) : (
        <>
          <input
            ref={zipInputRef}
            type="file"
            accept=".zip"
            style={{ display: "none" }}
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void handleZipFile(file) }}
            disabled={importing}
          />
          <div
            className={`skills-upload-zone${dragOver ? " is-dragover" : ""}${importing ? " is-loading" : ""}`}
            onClick={() => !importing && zipInputRef.current?.click()}
            onDragOver={e => { e.preventDefault(); setDragOver(true) }}
            onDragLeave={() => setDragOver(false)}
            onDrop={e => void onDropZone(e)}
            role="button"
            tabIndex={0}
            aria-label="选择 ZIP 文件"
            onKeyDown={e => { if (!importing && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); zipInputRef.current?.click() } }}
          >
            {importing ? (
              <span className="skills-upload-hint">正在处理…</span>
            ) : (
              <>
                <span className="skills-upload-icon">
                  <IconZip />
                </span>
                <span className="skills-upload-hint">点击选择或拖拽 ZIP 文件到这里</span>
                <span className="skills-hint">支持 .zip 格式</span>
              </>
            )}
          </div>
          <div className="skills-form-actions" style={{ marginTop: 16 }}>
            <button type="button" className="skills-btn" onClick={cancelForm} disabled={importing}>取消</button>
          </div>
        </>
      )}
    </div>
  }

  return <div className="skills-tab">
    <div className="skills-toolbar">
      <span className="skills-title">全局技能 <span className="skills-count">{skills.length} 项</span></span>
      <div className="skills-toolbar-actions">
        <button type="button" className="skills-btn is-icon" title="刷新" onClick={load} disabled={loading}>
          <IconRefresh /> 刷新
        </button>
        <button type="button" className="skills-btn is-icon" onClick={() => { setFormError(""); setImportUrl(""); setImportResult(null); setMode("import-url") }}>
          <IconLink /> URL 导入
        </button>
        <button type="button" className="skills-btn is-icon" onClick={() => { setFormError(""); setImportResult(null); setMode("import-zip") }}>
          <IconZip /> ZIP 上传
        </button>
        <button type="button" className="skills-btn is-primary is-icon" onClick={startCreate}>
          <IconPlus /> 新建技能
        </button>
      </div>
    </div>
    <div className="skills-hint-block">
      技能文件存放在 <code>{skillsDir || "正在读取服务端目录…"}</code>，启用的技能会出现在每个会话的技能列表中。
      直接将 <code>.md</code> 文件放入该目录后点击「刷新」即可自动识别。
    </div>
    {error ? <div className="skills-alert" role="alert">{error}</div> : null}
    {loading ? <div className="skills-status">正在加载…</div> : null}
    {!loading && !error && skills.length === 0 ? (
      <div className="skills-empty">
        <strong>暂无全局技能</strong>
        <span>点击「新建技能」创建第一个，或将 .md 文件放入 <code>{skillsDir}</code> 目录后刷新。</span>
      </div>
    ) : null}
    {skills.length > 0 ? (
      <div className="skills-list">
        {skills.map(skill => (
          <div key={skill.name} className={`skills-item${skill.enabled ? "" : " is-disabled"}`}>
            <label className="skills-toggle-wrap" title={skill.enabled ? "点击禁用" : "点击启用"}>
              <input type="checkbox" className="skills-toggle" checked={skill.enabled}
                onChange={() => void toggle(skill)} />
              <span className="skills-toggle-track" aria-hidden="true" />
            </label>
            <div className="skills-item-info">
              <span className="skills-item-name">{skill.name}</span>
              <span className="skills-item-desc">{skill.description}</span>
            </div>
            <div className="skills-item-actions">
              <button type="button" className="skills-action-btn" onClick={() => startEdit(skill.name)}>
                编辑
              </button>
              <button type="button" className="skills-action-btn is-danger"
                onClick={() => void confirmDelete(skill.name)}>
                删除
              </button>
            </div>
          </div>
        ))}
      </div>
    ) : null}

    {deletingName ? (
      <div className="skills-overlay" role="dialog" aria-modal="true" aria-label="确认删除">
        <div className="skills-dialog">
          <div className="skills-dialog-title">删除技能</div>
          <div className="skills-dialog-body">确定要删除技能 <strong>{deletingName}</strong> 吗？独立技能目录及其中的脚本、资源也会一并删除；若目录内还有其他技能，则只删除当前技能文件。此操作不可撤销。</div>
          <div className="skills-dialog-actions">
            <button type="button" className="skills-btn" onClick={() => setDeletingName(null)}>取消</button>
            <button type="button" className="skills-btn is-danger" onClick={() => void doDelete()}>删除</button>
          </div>
        </div>
      </div>
    ) : null}
  </div>
}
