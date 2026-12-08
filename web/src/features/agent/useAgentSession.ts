import { useCallback, useEffect, useRef, useState } from "react"
import type { FormEvent, KeyboardEvent, MouseEvent, SetStateAction } from "react"
import { normalizeMode } from "../../modes.ts"
import { sessionSkillSelection } from "../../skills.ts"
import { lastUserMessageTime } from "../../reflection.ts"
import { normalizeMessages, normalizeWarnings, parseSessionList, readError } from "../../api.ts"
import { formatClock, formatDuration, sessionProperties, userMessage } from "../../format.ts"
import type { ChatMessage, SessionItem, SessionList, SessionMenu } from "../../types.ts"
import { agentRequests, readEventStream } from "./api.ts"
import { useSessionSettings } from "./useSessionSettings.ts"
import { AgentStreams, applyAgentEvent } from "./streams.ts"

const POLL_MS = 1000
const OPEN_SESSION_KEY = "vector-open-session"

export function useAgentSession(homeActive: boolean) {
  const [sessions, setSessions] = useState<SessionItem[]>([])
  const [serverRunningIds, setServerRunningIds] = useState<string[]>([])
  const [openId, setOpenId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [draft, setDraft] = useState("")
  const [creating, setCreating] = useState(false)
  const [streams] = useState(() => new AgentStreams())
  const [, renderStreams] = useState(0)
  const [errorText, displayErrorText] = useState<string | null>(null)
  const [listReady, setListReady] = useState(false)
  const [modelName, setModelName] = useState("")
  const [now, setNow] = useState(() => Date.now())
  const [sessionMenu, setSessionMenu] = useState<SessionMenu | null>(null)
  const [propsId, setPropsId] = useState<string | null>(null)
  const [runnerChain, setRunnerChain] = useState("")
  const [runnerSubagents, setRunnerSubagents] = useState(false)

  const [queuedText, setQueuedText] = useState("")

  const openIdRef = useRef<string | null>(null)
  const readingStreamRef = useRef(false)
  const sendingRef = useRef(false)
  const savingModeRef = useRef(new Set<string>())
  const savingSkillsRef = useRef(new Set<string>())
  const settingsRevisionRef = useRef(0)
  const creatingRef = useRef(false)
  const pendingSessionRef = useRef<string | null>(null)
  const lastOriginRef = useRef<string>("")
  const messagesRef = useRef<ChatMessage[]>([])
  const cacheRef = useRef(new Map<string, ChatMessage[]>())
  const menuRef = useRef<HTMLDivElement | null>(null)
  const serverRunningRef = useRef<string[]>([])
  const listGenerationRef = useRef(0)
  const draftsRef = useRef(new Map<string, string>())
  const draftRef = useRef(draft)
  const errorsRef = useRef(new Map<string, string | null>())
  const queuedTextRef = useRef("")
  queuedTextRef.current = queuedText
  draftRef.current = draft

  const setSessionError = useCallback((id: string | null, update: SetStateAction<string | null>) => {
    const key = id ?? ""
    const previous = errorsRef.current.get(key) ?? null
    const value = typeof update === "function" ? update(previous) : update
    errorsRef.current.set(key, value)
    if (openIdRef.current === id) displayErrorText(value)
  }, [])
  const setErrorText = useCallback((update: SetStateAction<string | null>) => {
    setSessionError(openIdRef.current, update)
  }, [setSessionError])
  const isSessionRunning = useCallback((id: string | null) => !!id && (serverRunningRef.current.includes(id) || !!streams.get(id)?.active), [streams])

  const runningIds = [...new Set([...serverRunningIds, ...streams.activeIds()])]
  const runningId = openId && runningIds.includes(openId) ? openId : null
  const currentTurn = streams.get(openId)
  const readingStream = currentTurn?.active ?? false
  readingStreamRef.current = readingStream
  sendingRef.current = creating || readingStream
  lastOriginRef.current = currentTurn?.lastOrigin ?? ""
  const live = currentTurn?.live ?? null
  const runNote = currentTurn?.status && openId ? {id: openId, status: currentTurn.status} : null

  const publishStreams = useCallback(() => renderStreams(value => value + 1), [])

  const [scrollRequest, setScrollRequest] = useState(0)
  messagesRef.current = messages
  const refreshList = useCallback(async (): Promise<SessionList | null> => {
    const generation = ++listGenerationRef.current
    const settingsRevision = settingsRevisionRef.current
    try {
      const response = await agentRequests.listSessions()
      if (!response.ok) {
        if (response.status >= 400 && response.status < 500) {
          setErrorText(await readError(response))
        }
        return null
      }
      const data = parseSessionList(await response.json())
      if (!data) return null
      if (generation !== listGenerationRef.current) return data
      if (settingsRevision === settingsRevisionRef.current) setSessions(current => data.sessions.map(item =>
        savingModeRef.current.has(item.id) || savingSkillsRef.current.has(item.id) ? current.find(previous => previous.id === item.id) ?? item : item))
      serverRunningRef.current = data.running_ids
      setServerRunningIds(data.running_ids)
      setModelName(data.model)
      return data
    } catch {
      return null
    } finally {
      setListReady(true)
    }
  }, [setErrorText])

  const fetchSessionMessages = useCallback(async (id: string): Promise<ChatMessage[] | null> => {
    const settingsRevision = settingsRevisionRef.current
    const response = await agentRequests.session(id)
    if (!response.ok) {
      if (response.status >= 400 && response.status < 500) {
        const code = await readError(response)
        if (openIdRef.current === id) setErrorText(code)
        if (code !== "busy") await refreshList()
      }
      return null
    }
    const body = (await response.json()) as Record<string, unknown>
    if (settingsRevision === settingsRevisionRef.current && !savingModeRef.current.has(id) && !savingSkillsRef.current.has(id)) {
      setSessions(current => current.map(item => item.id === id ? { ...item, mode: normalizeMode(body.mode), skills: sessionSkillSelection(body) } : item))
    }
    const warnings = normalizeWarnings(body.warnings)
    if (settingsRevision === settingsRevisionRef.current && openIdRef.current === id) {
      setErrorText(current => openIdRef.current === id
        ? warnings[0] ?? (current?.startsWith("session_") ? null : current)
        : current)
    }
    if (openIdRef.current === id && typeof body.runner_chain === "string") {
      setRunnerChain(body.runner_chain)
      setRunnerSubagents(body.subagents === true)
    }
    return normalizeMessages(body.messages)
  }, [refreshList, setErrorText])

  useEffect(() => {
    if (!homeActive) return
    void refreshList()
    const timer = window.setInterval(() => void refreshList(), 4000)
    return () => window.clearInterval(timer)
  }, [homeActive, refreshList])

  useEffect(() => {
    void (async () => {
      const data = await refreshList()
      const saved = sessionStorage.getItem(OPEN_SESSION_KEY)
      if (!data || !saved || !data.sessions.some(item => item.id === saved)) return
      rememberOpen(saved)
      const loaded = await fetchSessionMessages(saved)
      if (!loaded || openIdRef.current !== saved) return
      cacheRef.current.set(saved, loaded)
      setMessages(loaded)
    })()
  }, [refreshList, fetchSessionMessages])

  useEffect(() => {
    if (openId) sessionStorage.setItem(OPEN_SESSION_KEY, openId)
  }, [openId])

  useEffect(() => {
    if (sessionMenu === null) return
    function onPointerDown(event: PointerEvent) {
      const target = event.target
      if (target instanceof Node && menuRef.current?.contains(target)) return
      setSessionMenu(null)
    }
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") setSessionMenu(null)
    }
    function closeMenu() {
      setSessionMenu(null)
    }
    window.addEventListener("pointerdown", onPointerDown)
    window.addEventListener("keydown", onKey)
    window.addEventListener("scroll", closeMenu, true)
    return () => {
      window.removeEventListener("pointerdown", onPointerDown)
      window.removeEventListener("keydown", onKey)
      window.removeEventListener("scroll", closeMenu, true)
    }
  }, [sessionMenu])

  useEffect(() => {
    if (runningIds.length === 0) return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [runningIds.length])

  useEffect(() => {
    let stopped = false
    let pending = false
    const timer = window.setInterval(() => {
      if (pending) return
      pending = true
      void (async () => {
        try {
          const data = await refreshList()
          if (!data || stopped) return
          const current = openIdRef.current
          if (!current || streams.get(current)?.active) return
          const queued = queuedTextRef.current
          if (queued && !data.running_ids.includes(current)) {
            setQueuedText("")
            queuedTextRef.current = ""
            void send(queued, true)
            return
          }
          const loaded = await fetchSessionMessages(current)
          if (stopped || streams.get(current)?.active) return
          if (loaded && openIdRef.current === current) {
            cacheRef.current.set(current, loaded)
            setMessages(loaded)
            if (!data.running_ids.includes(current)) setErrorText(prev => prev === "busy" ? null : prev)
          }
        } catch {
          return
        } finally {
          pending = false
        }
      })()
    }, POLL_MS)
    return () => {
      stopped = true
      window.clearInterval(timer)
    }
  }, [streams, refreshList, fetchSessionMessages])

  function rememberOpen(id: string) {
    openIdRef.current = id
    readingStreamRef.current = streams.get(id)?.active ?? false
    sendingRef.current = readingStreamRef.current
    setOpenId(id)
  }

  const openSession = sessions.find(session => session.id === openId) ?? null
  const settings = useSessionSettings({ openSession, openIdRef, isSessionRunning, savingModeRef, savingSkillsRef, settingsRevisionRef, setSessions, setSessionError })
  const { savingMode, savingSkills, setSkillOpen } = settings
  async function deleteSession(id: string) {
    if (serverRunningRef.current.includes(id) || streams.get(id)?.active) {
      setSessionError(id, "busy")
      setSessionMenu(null)
      return
    }
    try {
      const response = await agentRequests.deleteSession(id)
      if (!response.ok) {
        if (response.status >= 400 && response.status < 500) setSessionError(id, await readError(response))
        return
      }
      setSessions((current) => current.filter((item) => item.id !== id))
      cacheRef.current.delete(id)
      streams.remove(id)
      draftsRef.current.delete(id)
      errorsRef.current.delete(id)
      if (openIdRef.current === id) {
        openIdRef.current = null
        setOpenId(null)
        setMessages([])
        messagesRef.current = []
        setErrorText(null)
        readingStreamRef.current = false
        sendingRef.current = false
        setSkillOpen(false)
        sessionStorage.removeItem(OPEN_SESSION_KEY)
      }
      setSessionMenu(null)
      if (propsId === id) setPropsId(null)
    } catch {
      setSessionError(id, "bad_request")
    }
  }

  function openSessionMenu(event: MouseEvent<HTMLElement>, id: string) {
    event.preventDefault()
    const width = 140
    const height = 76
    setSessionMenu({
      id,
      x: Math.max(8, Math.min(event.clientX, window.innerWidth - width - 8)),
      y: Math.max(8, Math.min(event.clientY, window.innerHeight - height - 8)),
    })
  }

  async function selectSession(id: string) {
    if (creatingRef.current) return
    setSkillOpen(false)
    setQueuedText("")
    queuedTextRef.current = ""
    const previous = openIdRef.current
    if (previous && previous !== id) cacheRef.current.set(previous, messagesRef.current)
    if (previous !== id) draftsRef.current.set(previous ?? "", draftRef.current)
    rememberOpen(id)
    setDraft(draftsRef.current.get(id) ?? streams.get(id)?.rejectedText ?? "")
    setRunnerChain("")
    setRunnerSubagents(false)
    setErrorText(errorsRef.current.has(id) ? errorsRef.current.get(id)! : streams.get(id)?.error ?? null)
    messagesRef.current = cacheRef.current.get(id) ?? []
    setMessages(messagesRef.current)
    if (streams.get(id)?.active) {
      const cached = cacheRef.current.get(id)
      if (cached) setMessages(cached)
      return
    }
    const loaded = await fetchSessionMessages(id)
    if (!loaded || openIdRef.current !== id) return
    if (streams.get(id)?.active) {
      const cached = cacheRef.current.get(id)
      if (cached) setMessages(cached)
      return
    }
    cacheRef.current.set(id, loaded)
    setMessages(loaded)
  }

  function createSession() {
    if (creatingRef.current) return
    const previous = openIdRef.current
    if (previous) cacheRef.current.set(previous, messagesRef.current)
    if (previous) draftsRef.current.set(previous, draftRef.current)
    openIdRef.current = null
    readingStreamRef.current = false
    sendingRef.current = false
    setOpenId(null)
    sessionStorage.removeItem(OPEN_SESSION_KEY)
    messagesRef.current = []
    setMessages([])
    setDraft("")
    setRunnerChain("")
    setRunnerSubagents(false)
    setErrorText(null)
    setSkillOpen(false)
    setSessionMenu(null)
    pendingSessionRef.current = null
    settings.resetDraftSettings()
  }

  async function rollbackSend(sessionId: string, text: string) {
    const next = [...(cacheRef.current.get(sessionId) ?? [])]
    const last = next[next.length - 1]
    if (last?.role === "user" && last.content === text) next.pop()
    cacheRef.current.set(sessionId, next)
    const turn = streams.get(sessionId)
    if (turn) turn.rejectedText = text
    if (!draftsRef.current.get(sessionId)) draftsRef.current.set(sessionId, text)
    if (openIdRef.current === sessionId) {
      setMessages(next)
      setDraft(current => current.trim() === "" ? text : current)
    }
  }

  async function noteRejectedSend(sessionId: string, code: string | null) {
    const listed = await refreshList()
    if (code === "busy" && listed === null) {
      serverRunningRef.current = [...new Set([...serverRunningRef.current, sessionId])]
      setServerRunningIds(serverRunningRef.current)
    }
  }

  async function stopRun() {
    const sessionId = openIdRef.current
    if (!sessionId) return
    try {
      await agentRequests.stopSession(sessionId)
    } catch {
      setSessionError(sessionId, "bad_request")
    }
  }

  async function send(textOverride?: string, force = false) {
    const text = textOverride ?? draft
    if (text.trim() === "") return
    let sessionId = openIdRef.current
    if (creatingRef.current || savingModeRef.current.has(sessionId ?? "") || savingSkillsRef.current.has(sessionId ?? "")) return
    if (!force && isSessionRunning(sessionId)) {
      setQueuedText(text)
      queuedTextRef.current = text
      if (!textOverride) { setDraft(""); if (sessionId) draftsRef.current.delete(sessionId) }
      return
    }
    if (!sessionId) {
      creatingRef.current = true
      setCreating(true)
      setErrorText(null)
      try {
        if (!pendingSessionRef.current) {
          const response = await agentRequests.createSession()
          if (!response.ok) throw new Error(await readError(response))
          const body = await response.json() as {id?: unknown}
          if (typeof body.id !== "string" || !body.id) throw new Error("bad_request")
          pendingSessionRef.current = body.id
        }
        sessionId = pendingSessionRef.current
        if (settings.draftMode !== "react") {
          const modeResponse = await agentRequests.setMode(sessionId, settings.draftMode)
          if (!modeResponse.ok) throw new Error(await readError(modeResponse))
        }
        if (settings.draftSkills !== null) {
          const skillsResponse = await agentRequests.setSkills(sessionId, settings.draftSkills)
          if (!skillsResponse.ok) throw new Error(await readError(skillsResponse))
        }
        rememberOpen(sessionId)
        setSessions(current => [{id: sessionId!, title: text.trim(), updated_at: Date.now() / 1000,
          mode: settings.draftMode, skills: settings.draftSkills, started_at: null, duration_ms: null}, ...current.filter(item => item.id !== sessionId)])
        pendingSessionRef.current = null
      } catch (error) {
        setErrorText(error instanceof Error ? error.message : "error")
        sendingRef.current = false
        return
      } finally {
        creatingRef.current = false
        setCreating(false)
      }
    }
    const turn = streams.begin(sessionId)
    if (!turn) return
    readingStreamRef.current = true
    sendingRef.current = true
    publishStreams()
    setScrollRequest(value => value + 1)
    setDraft("")
    draftsRef.current.delete(sessionId)
    setErrorText(null)
    const next = [...messagesRef.current, userMessage(text)]
    cacheRef.current.set(sessionId, next)
    messagesRef.current = next
    setMessages(next)

    try {
      let response: Response
      try {
        response = await agentRequests.sendMessage(sessionId, text)
      } catch {
        turn.error = "bad_request"
        setSessionError(sessionId, turn.error)
        await rollbackSend(sessionId, text)
        await noteRejectedSend(sessionId, null)
        return
      }

      if (!response.ok) {
        const code = await readError(response)
        turn.error = code
        setSessionError(sessionId, code)
        await rollbackSend(sessionId, text)
        await noteRejectedSend(sessionId, code)
        return
      }

      serverRunningRef.current = [...new Set([...serverRunningRef.current, sessionId])]
      setServerRunningIds(serverRunningRef.current)
      setNow(Date.now())
      setSessions((current) =>
        current.map((item) =>
          item.id === sessionId
            ? { ...item, started_at: Date.now() / 1000, duration_ms: null }
            : item,
        ),
      )

      const { completed, status } = await readEventStream(response, (event) => {
        const reload = applyAgentEvent(turn, event)
        publishStreams()
        if (reload) {
          void fetchSessionMessages(sessionId).then(loaded => {
            if (!loaded || !turn.active || streams.get(sessionId) !== turn) return
            cacheRef.current.set(sessionId, loaded)
            if (openIdRef.current === sessionId) setMessages(loaded)
          }).catch(() => undefined)
        }
      })

      if (completed) {
        const loaded = await fetchSessionMessages(sessionId)
        await refreshList()
        if (loaded) {
          cacheRef.current.set(sessionId, loaded)
          if (openIdRef.current === sessionId) setMessages(loaded)
          turn.live = {thinking: "", text: "", tools: [], children: []}
        }
        turn.status = status ?? null
        return
      }

      const listed = await refreshList()
      if (listed && !listed.running_ids.includes(sessionId)) {
        const loaded = await fetchSessionMessages(sessionId)
        if (loaded) {
          cacheRef.current.set(sessionId, loaded)
          if (openIdRef.current === sessionId) setMessages(loaded)
          turn.live = {thinking: "", text: "", tools: [], children: []}
        }
      }
    } catch {
      turn.error = "bad_request"
      setSessionError(sessionId, turn.error)
      await refreshList()
    } finally {
      streams.finish(sessionId, turn)
      if (openIdRef.current === sessionId) {
        readingStreamRef.current = false
        sendingRef.current = false
      }
      publishStreams()
      const queued = queuedTextRef.current
      if (queued && openIdRef.current === sessionId) {
        setQueuedText("")
        queuedTextRef.current = ""
        void send(queued, true)
      }
    }
  }

  function onDraftKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey) return
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return
    event.preventDefault()
    void send()
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void send()
  }

  function sendText(text: string) {
    void send(text)
  }

  const selectedSkills = openSession ? openSession.skills : settings.draftSkills
  const mode = openSession?.mode ?? settings.draftMode
  const propsSession = sessions.find((session) => session.id === propsId) ?? null
  const propsTiming = propsSession
    ? sessionProperties(propsSession, runningIds.includes(propsSession.id), now)
    : null
  const inputLocked = readingStream || creating || savingMode || savingSkills
  const composerLocked = creating || savingMode || savingSkills
  const showLive =
    live !== null &&
    readingStream &&
    (live.thinking !== "" || live.text !== "" || live.tools.length > 0)
  const visibleStatus =
    runNote && runNote.id === openId && runNote.status !== "complete" && runNote.status !== "awaiting_user"
      ? runNote.status
      : null
  const liveSentAt = lastUserMessageTime(messages)
  const liveTiming =
    liveSentAt == null
      ? null
      : `${formatClock(now / 1000)} · 耗时 ${formatDuration(Math.max(0, now - liveSentAt * 1000))}`

  return { sessions, runningIds, runningId, openId, messages, draft, setDraft, readingStream, readingStreamRef, live, runNote, errorText, setErrorText, listReady, modelName, now, sessionMenu, setSessionMenu, propsId, setPropsId, menuRef, runnerChain, runnerSubagents, lastOriginRef, scrollRequest, openSession, selectedSkills, mode, inputLocked, composerLocked, queuedText, setQueuedText, showLive, visibleStatus, liveTiming, propsSession, propsTiming, createSession, selectSession, deleteSession, openSessionMenu, stopRun, onDraftKeyDown, onSubmit, sendText, refreshList, ...settings }
}
