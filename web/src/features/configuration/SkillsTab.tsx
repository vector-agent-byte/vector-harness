import React, { useEffect, useState } from "react"
import { skillsApi } from "./skills-api.ts"
import type { Skill, SkillDetail } from "./skills-api.ts"

type FormState = { name: string; description: string; body: string }
type Mode = "list" | "create" | "edit"

const EMPTY: FormState = { name: "", description: "", body: "" }

function IconPlus() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M8 2v12M2 8h12"/></svg>
}

function IconEdit() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M11 2l3 3-8 8H3v-3z"/></svg>
}

function IconDelete() {
  return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M2 4h12M5 4V3a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v1M13 4l-1 9a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1L3 4"/></svg>
}

export default function SkillsTab() {
  const [skills, setSkills] = useState<Skill[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [mode, setMode] = useState<Mode>("list")
  const [form, setForm] = useState<FormState>(EMPTY)
  const [editingName, setEditingName] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState("")
  const [deletingName, setDeletingName] = useState<string | null>(null)

  function load() {
    setLoading(true)
    skillsApi.list().then(list => {
      setSkills(list)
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

  return <div className="skills-tab">
    <div className="skills-toolbar">
      <span className="skills-title">全局技能 <span className="skills-count">{skills.length} 项</span></span>
      <button type="button" className="skills-btn is-primary is-icon" onClick={startCreate}>
        <IconPlus /> 新建技能
      </button>
    </div>
    <div className="skills-hint-block">
      技能文件存放在 <code>~/.vector/skills/</code>，启用的技能会出现在每个会话的技能列表中。
    </div>
    {error ? <div className="skills-alert" role="alert">{error}</div> : null}
    {loading ? <div className="skills-status">正在加载…</div> : null}
    {!loading && !error && skills.length === 0 ? (
      <div className="skills-empty">
        <strong>暂无全局技能</strong>
        <span>点击「新建技能」创建第一个，或将 .md 文件放入 ~/.vector/skills/ 目录。</span>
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
              <button type="button" className="skills-icon-btn" title="编辑" onClick={() => startEdit(skill.name)}>
                <IconEdit />
              </button>
              <button type="button" className="skills-icon-btn is-danger" title="删除"
                onClick={() => void confirmDelete(skill.name)}>
                <IconDelete />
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
          <div className="skills-dialog-body">确定要删除技能 <strong>{deletingName}</strong> 吗？此操作不可撤销。</div>
          <div className="skills-dialog-actions">
            <button type="button" className="skills-btn" onClick={() => setDeletingName(null)}>取消</button>
            <button type="button" className="skills-btn is-danger" onClick={() => void doDelete()}>删除</button>
          </div>
        </div>
      </div>
    ) : null}
  </div>
}
