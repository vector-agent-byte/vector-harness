import { useCallback, useEffect, useRef, useState } from "react"
import type { Dispatch, RefObject, SetStateAction } from "react"
import { normalizeMode } from "../../modes.ts"
import type { ModeId } from "../../modes.ts"
import { availableSkillSelection, sessionSkillSelection } from "../../skills.ts"
import type { SkillSelection } from "../../skills.ts"
import { parseSkills, readError } from "../../api.ts"
import { errorLabel } from "../../format.ts"
import type { SessionItem, SkillItem } from "../../types.ts"
import { agentRequests } from "./api.ts"

type SettingsContext = {
  openSession: SessionItem | null
  openIdRef: RefObject<string | null>
  isSessionRunning: (id: string | null) => boolean
  savingModeRef: RefObject<Set<string>>
  savingSkillsRef: RefObject<Set<string>>
  settingsRevisionRef: RefObject<number>
  setSessions: Dispatch<SetStateAction<SessionItem[]>>
  setSessionError: (id: string | null, update: SetStateAction<string | null>) => void
}

export function useSessionSettings({ openSession, openIdRef, isSessionRunning, savingModeRef, savingSkillsRef, settingsRevisionRef, setSessions, setSessionError }: SettingsContext) {
  const [, renderSaving] = useState(0)
  const savingMode = savingModeRef.current.has(openIdRef.current ?? "")
  const savingSkills = savingSkillsRef.current.has(openIdRef.current ?? "")
  const [draftMode, setDraftMode] = useState<ModeId>("react")
  const [draftSkills, setDraftSkills] = useState<SkillSelection>(null)
  const [skills, setSkills] = useState<SkillItem[]>([])
  const [skillOpen, setSkillOpen] = useState(false)
  const [skillDraft, setSkillDraft] = useState<SkillSelection>(null)
  const [skillSearch, setSkillSearch] = useState("")
  const [skillError, setSkillError] = useState<string | null>(null)
  const skillSessionRef = useRef<string | null>(null)
  const loadSkills = useCallback(async () => {
    try {
      const response = await agentRequests.skills()
      if (!response.ok) {
        setSkills([])
        return
      }
      const available = parseSkills(await response.json())
      setSkills(available)
      setSkillDraft(current => availableSkillSelection(current, available.map(skill => skill.name)))
    } catch {
      setSkills([])
    }
  }, [])


  useEffect(() => { void loadSkills() }, [loadSkills])
  useEffect(() => {
    if (!skillOpen) return
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape" && !savingSkillsRef.current.has(skillSessionRef.current ?? "")) setSkillOpen(false)
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [skillOpen, savingSkillsRef])

  async function chooseMode(mode: ModeId) {
    const sessionId = openIdRef.current
    if (isSessionRunning(sessionId) || savingModeRef.current.has(sessionId ?? "") || savingSkillsRef.current.has(sessionId ?? "")) return
    if (!sessionId) {
      setDraftMode(mode)
      return
    }
    savingModeRef.current.add(sessionId)
    settingsRevisionRef.current += 1
    renderSaving(value => value + 1)
    try {
      const response = await agentRequests.setMode(sessionId, mode)
      if (!response.ok) {
        setSessionError(sessionId, await readError(response))
        return
      }
      const body = (await response.json()) as { mode?: unknown }
      setSessions(current => current.map(item => item.id === sessionId ? { ...item, mode: normalizeMode(body.mode) } : item))
      setSessionError(sessionId, null)
    } catch {
      setSessionError(sessionId, "bad_request")
    } finally {
      settingsRevisionRef.current += 1
      savingModeRef.current.delete(sessionId)
      renderSaving(value => value + 1)
    }
  }

  function openSkillPicker() {
    if (isSessionRunning(openIdRef.current) || savingMode || savingSkills) return
    skillSessionRef.current = openSession?.id ?? null
    const selected = openSession ? openSession.skills : draftSkills
    setSkillDraft(selected === null ? null : [...selected])
    setSkillSearch("")
    setSkillError(null)
    setSkillOpen(true)
    void loadSkills()
  }

  async function saveSkills() {
    const sessionId = skillSessionRef.current
    if (isSessionRunning(sessionId) || savingSkillsRef.current.has(sessionId ?? "") || savingModeRef.current.has(sessionId ?? "")) return
    if (!sessionId) {
      if (openIdRef.current) return
      setDraftSkills(skillDraft)
      setSkillOpen(false)
      return
    }
    savingSkillsRef.current.add(sessionId)
    settingsRevisionRef.current += 1
    renderSaving(value => value + 1)
    setSkillError(null)
    try {
      const response = await agentRequests.setSkills(sessionId, skillDraft)
      if (!response.ok) {
        const code = await readError(response)
        setSessionError(sessionId, code)
        if (openIdRef.current === sessionId && skillSessionRef.current === sessionId) setSkillError(errorLabel(code))
        return
      }
      const body = (await response.json()) as Record<string, unknown>
      setSessions((current) =>
        current.map((item) => (item.id === sessionId ? { ...item, skills: sessionSkillSelection(body) } : item)),
      )
      setSessionError(sessionId, null)
      if (openIdRef.current === sessionId && skillSessionRef.current === sessionId) setSkillOpen(false)
    } catch {
      setSessionError(sessionId, "bad_request")
      if (openIdRef.current === sessionId && skillSessionRef.current === sessionId) setSkillError("技能选择保存失败，请重试")
    } finally {
      settingsRevisionRef.current += 1
      savingSkillsRef.current.delete(sessionId)
      renderSaving(value => value + 1)
    }
  }

  const skillOptions = skills.filter(skill => `${skill.name} ${skill.description}`.toLowerCase().includes(skillSearch.trim().toLowerCase()))

  function resetDraftSettings() {
    setDraftMode("react")
    setDraftSkills(null)
  }

  return { skills, draftMode, draftSkills, resetDraftSettings, savingMode, savingSkills, skillOpen, setSkillOpen, skillDraft, setSkillDraft, skillSearch, setSkillSearch, skillError, skillOptions, chooseMode, openSkillPicker, saveSkills }
}
