import {useEffect, useRef, useState} from "react"
import type {FormEvent, KeyboardEvent} from "react"
import {useTasks} from "../tasks/useTasks.ts"
import type {ResearchSnapshot} from "./types.ts"
import {appendModelLog, modelLogsFromMessages} from "../autoresearch/logs.ts"
import type {ModelLog} from "../autoresearch/logs.ts"
import type {StreamEvent} from "../../types.ts"

export const statusLabels = {
    idle: "等待开始",
    running: "研究进行中",
    completed: "研究完成",
    stopped: "已停止",
    error: "研究出错",
    interrupted: "执行中断"
}

export const MAX_DIRECTIONS = 12

export function useDeepResearch() {

    const [sidebarWidth, setSidebarWidth] = useState<number | undefined>(undefined)
    const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
    const [openId, setOpenId] = useState<string | null>(() => {
        try {
            return localStorage.getItem("vh-research-open")
        } catch {
            return null
        }
    })
    const [topicDraft, setTopicDraft] = useState("")
    const [engine, setEngine] = useState<"advanced" | "standard">("advanced")
    const [directionChoice, setDirectionChoice] = useState("auto")
    const [customDirections, setCustomDirections] = useState("")
    const [directionsError, setDirectionsError] = useState("")
    const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null)
    const [copied, setCopied] = useState(false)
    const [logOpen, setLogOpen] = useState(false)
    const [followUpDraft, setFollowUpDraft] = useState("")
    const [reportRound, setReportRound] = useState<number | null>(null)
    const [instructionOpen, setInstructionOpen] = useState(false)
    const [copiedInstruction, setCopiedInstruction] = useState(false)
    const [starting, setStarting] = useState(false)
    const [liveLogs, setLiveLogs] = useState<Record<string, ModelLog[]>>({})
    const launchLock = useRef(false)
    const controller = useTasks<ResearchSnapshot>("deepresearch", openId)
    const {tasks: sessions, error: errorText, setError: setErrorText} = controller
    const task = sessions.find(item => item.id === openId)
    const detail = openId ? controller.details[openId] : undefined
    const messages = detail?.messages ?? []
    const openSession = task ? {
        ...task,
        topic: task.topic ?? task.config.topic ?? "深度研究",
        messages
    } : null
    const logs = openId && controller.streamingIds.has(openId)
        ? liveLogs[openId] ?? modelLogsFromMessages(messages)
        : modelLogsFromMessages(messages)
    const warnings = detail?.warnings ?? []
    const sessionDone = openSession?.status === "completed"
    const isRunning = openId !== null && controller.isTaskRunning(openId)
    const running = isRunning
    const activeTaskId = isRunning ? openId : null
    const tasks = openSession?.tasks ?? []
    const progress = openSession?.progress ?? {done: 0, total: 0}
    const selectedTask = tasks.find(item => item.id === selectedTaskId) ?? tasks.find(item => item.status === "in_progress") ?? tasks[0] ?? null
    const selectedTaskIndex = selectedTask ? tasks.indexOf(selectedTask) : null

    function setSelectedTaskIndex(index: number | null) {
        setSelectedTaskId(index === null ? null : tasks[index]?.id ?? null)
    }

    const taskDetail = selectedTask ? openSession?.details?.[selectedTask.id] ?? null : null
    const totalEvents = openSession?.messages.length ?? 0
    const childEvents = openSession?.messages.reduce((total, message) => total + (message.tool_calls ?? []).reduce((count, call) => count + (call.child?.tools.length ?? 0) + (call.child?.text || ["error", "max_steps", "interrupted"].includes(call.child?.status ?? "") ? 1 : 0), 0), 0) ?? 0
    const runtime = detail?.runtime
    const stopping = openId !== null && controller.isTaskStopping(openId)
    useEffect(() => {
        if (controller.loaded && openId && !sessions.some(session => session.id === openId)) {
            setOpenId(null)
            setSelectedTaskId(null)
            setReportRound(null)
        }
    }, [openId, sessions, controller.loaded])
    useEffect(() => {
        try {
            if (openId) localStorage.setItem("vh-research-open", openId)
            else localStorage.removeItem("vh-research-open")
        } catch {
        }
    }, [openId])

    function resolveDirections(): number | null | undefined {
        if (directionChoice === "auto") return null
        const raw = directionChoice === "custom" ? customDirections.trim() : directionChoice
        const parsed = Number(raw)
        if (!raw || !Number.isInteger(parsed) || parsed < 1 || parsed > MAX_DIRECTIONS) return undefined
        return parsed
    }

    function chooseDirection(value: string) {
        setDirectionChoice(value)
        setDirectionsError("")
    }

    function changeCustomDirections(value: string) {
        setCustomDirections(value)
        setDirectionsError("")
    }

    function captureLogs(id: string) {
        return (event: StreamEvent) => setLiveLogs(previous => ({
            ...previous,
            [id]: appendModelLog(previous[id] ?? [], event)
        }))
    }

    async function startResearch() {
        const directions = resolveDirections()
        if (directions === undefined) {
            setDirectionsError(`请填写 1-${MAX_DIRECTIONS} 之间的整数，或选择自动。`)
            return
        }
        if (launchLock.current || !topicDraft.trim()) return
        launchLock.current = true
        setStarting(true)
        setErrorText("", null)
        let created: ResearchSnapshot
        try {
            created = await controller.create({topic: topicDraft.trim(), engine,
                ...(directions === null ? {} : {directions})})
            setOpenId(created.id)
            setSelectedTaskIndex(null)
        } catch (reason) {
            setErrorText(String(reason), null)
            return
        } finally {
            launchLock.current = false;
            setStarting(false)
        }
        await controller.run(created.id, undefined, captureLogs(created.id)).catch(() => undefined)
    }

    async function stopResearch() {
        if (!activeTaskId || stopping) return
        await controller.stop(activeTaskId).catch(() => undefined)
    }

    async function resumeResearch() {
        if (!openId || controller.isTaskRunning(openId)) return
        await controller.run(openId, "请基于已有研究记录与已保存产物继续完成研究。先核对现有成果，避免重复执行已完成的工作；明确说明无法恢复的部分。", captureLogs(openId)).catch(() => undefined)
    }

    async function refreshStatus() {
        if (!openId) return
        try {await controller.reload(openId)} catch {}
    }

    async function runIdleTask() {
        if (!openId || controller.isTaskRunning(openId)) return
        await controller.run(openId, undefined, captureLogs(openId)).catch(() => undefined)
    }

    async function removeTask(id = openId) {
        if (!id || controller.isTaskRunning(id)) return false
        setErrorText("", id)
        try {
            await controller.remove(id)
            return true
        } catch (reason) {
            setErrorText(String(reason), id)
            return false
        }
    }

    async function sendFollowUp() {
        if (!openId || controller.isTaskRunning(openId) || !followUpDraft.trim()) return
        const text = followUpDraft.trim()
        setFollowUpDraft("")
        setReportRound(null)
        await controller.run(openId, text, captureLogs(openId)).catch(() => undefined)
    }

    function onTopicKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
        if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
            event.preventDefault();
            void startResearch()
        }
    }

    function onFormSubmit(event: FormEvent) {
        event.preventDefault();
        void startResearch()
    }

    function switchSession(id: string) {
        setOpenId(id);
        setSelectedTaskIndex(null);
        setLogOpen(false);
        setInstructionOpen(false)
        setFollowUpDraft("")
        setReportRound(null)
    }

    function newTask() {
        setOpenId(null)
        setTopicDraft("")
        setEngine("advanced")
        setDirectionChoice("auto")
        setCustomDirections("")
        setDirectionsError("")
        setSelectedTaskId(null)
        setFollowUpDraft("")
        setReportRound(null)
        setLogOpen(false)
        setInstructionOpen(false)
        setErrorText("", null)
    }

    function copyPath(value: string) {
        void navigator.clipboard.writeText(value).then(() => {
            setCopied(true);
            setTimeout(() => setCopied(false), 1500)
        })
    }

    const statusLabel = isRunning ? statusLabels.running : statusLabels[openSession?.status ?? "idle"]
    const statusClass = isRunning ? "research-status-running" : sessionDone ? "research-status-done" : openSession?.status === "error" ? "research-status-error" : "research-status-idle"

    return {
        isTaskRunning: controller.isTaskRunning,
        sidebarWidth,
        setSidebarWidth,
        sidebarCollapsed,
        setSidebarCollapsed,
        openId,
        topicDraft,
        setTopicDraft,
        engine,
        setEngine,
        directionChoice,
        customDirections,
        directionsError,
        chooseDirection,
        changeCustomDirections,
        selectedTaskIndex,
        setSelectedTaskIndex,
        copied,
        logOpen,
        setLogOpen,
        followUpDraft,
        setFollowUpDraft,
        reportRound,
        setReportRound,
        instructionOpen,
        setInstructionOpen,
        copiedInstruction,
        setCopiedInstruction,
        sessions,
        errorText,
        openSession,
        logs,
        warnings,
        sessionDone,
        isRunning,
        running,
        starting,
        newTask,
        tasks,
        progress,
        selectedTask,
        taskDetail,
        totalEvents,
        childEvents,
        statusLabel,
        statusClass,
        stopResearch,
        stopping,
        resumeResearch,
        refreshStatus,
        runtime,
        lastSyncedAt: openId ? controller.lastSyncedAt[openId] : undefined,
        syncError: controller.listError || (openId ? controller.syncErrors[openId] ?? "" : ""),
        sendFollowUp,
        onTopicKeyDown,
        onFormSubmit,
        switchSession,
        copyPath,
        activeTaskId,
        runIdleTask,
        removeTask
    }
}
