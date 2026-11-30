import {useEffect, useReducer, useRef, useState} from "react"
import type {FormEvent} from "react"
import {useTasks} from "../tasks/useTasks.ts"
import {requestJson} from "../tasks/api.ts"
import type {TaskStatus} from "../tasks/api.ts"
import type {ModelConfig, Experiment} from "./config.ts"
import type {ModelSnapshot, ModelOptions, ModelTemplate} from "./types.ts"
import {demoConfig, demoSnapshot} from "./demo.ts"
import {appendModelLog, modelLogsFromMessages} from "./logs.ts"
import type {ModelLog} from "./logs.ts"
import {canSubmitModelDraft, fieldChoices, fieldInputProps, initialModelDraft, modelDraftReducer} from "./options.ts"

export const statusLabels: Record<TaskStatus, string> = {
    idle: "等待开始",
    running: "探索中",
    completed: "执行结束",
    stopped: "已停止",
    error: "执行失败",
    interrupted: "执行中断"
}

export function useAutoresearch() {

    const [sidebarWidth, setSidebarWidth] = useState<number | undefined>(undefined)
    const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
    const [openId, setOpenId] = useState<string | null>(() => {
        try {return localStorage.getItem("vh-autoresearch-open")} catch {return null}
    })
    const [draft, dispatchDraft] = useReducer(modelDraftReducer, initialModelDraft)
    const {config, options, error: optionsError} = draft
    const optionsReady = canSubmitModelDraft(draft)
    const [optionsRevision, setOptionsRevision] = useState(0)
    const [tab, setTab] = useState("experiments")
    const [selectedId, setSelectedId] = useState(0)
    const [filter, setFilter] = useState("all")
    const [detailTab, setDetailTab] = useState("plan")
    const [advanced, setAdvanced] = useState(false)
    const [search, setSearch] = useState("")
    const [notices, setNotices] = useState<Record<string, string>>({})
    const notice = notices[openId ?? ""] ?? ""
    const setNotice = (text: string, id: string | null = openId) => setNotices(previous => ({...previous, [id ?? ""]: text}))
    const [starting, setStarting] = useState(false)
    const [parent, setParent] = useState<(Experiment & { sessionId: string }) | undefined>()
    const launchLock = useRef(false)
    const [liveLogs, setLiveLogs] = useState<Record<string, ModelLog[]>>({})
    const controller = useTasks<ModelSnapshot>("autoresearch", openId)
    const {tasks: sessions, error, setError} = controller
    useEffect(() => {
        try {
            if (openId) localStorage.setItem("vh-autoresearch-open", openId)
            else localStorage.removeItem("vh-autoresearch-open")
        } catch {}
    }, [openId])
    useEffect(() => {
        if (controller.loaded && openId && openId !== "demo" && !sessions.some(task => task.id === openId)) setOpenId(null)
    }, [controller.loaded, openId, sessions])
    const demo = openId === "demo"
    const task = sessions.find(item => item.id === openId)
    const detail = openId ? controller.details[openId] : undefined
    const warnings = detail?.warnings ?? []
    const session = task ? {
        ...task,
        output: task.output ?? "",
        logs: controller.streamingIds.has(task.id) ? liveLogs[task.id] ?? modelLogsFromMessages(detail?.messages ?? []) : modelLogsFromMessages(detail?.messages ?? [])
    } : undefined
    const currentConfig = demo ? demoConfig : session?.config ?? config
    const snapshot: Partial<ModelSnapshot> = demo ? demoSnapshot : session ?? {}
    const experiments = snapshot.experiments ?? []
    const best = experiments.find(item => item.id === snapshot.bestId)
    const selected = experiments.find(item => item.id === selectedId) ?? experiments[0]
    const running = session && controller.isTaskRunning(session.id) ? session : undefined
    const busy = !!running
    const stopping = openId !== null && controller.isTaskStopping(openId)
    const viewing = demo || !!session
    const improvement = snapshot.improvement ?? null
    const metricDirection = snapshot.metricDirection
    const filtered = experiments.filter(item => filter === "all" || (filter === "best" ? item.isBest === true || item.id === snapshot.bestId : item.improved === true))
    useEffect(() => {
        let active = true
        let generation = 0
        const load = () => {
            const request = ++generation
            dispatchDraft({type: "loading"})
            void requestJson<ModelOptions>("/api/autoresearch/options").then(options => {
                if (active && request === generation) dispatchDraft({type: "loaded", options})
            }).catch(reason => {
                if (active && request === generation) dispatchDraft({type: "failed", error: String(reason)})
            })
        }
        load()
        window.addEventListener("focus", load)
        return () => {
            active = false
            window.removeEventListener("focus", load)
        }
    }, [optionsRevision])

    function refreshOptions() {
        dispatchDraft({type: "loading"})
        setOptionsRevision(previous => previous + 1)
    }

    function change<Key extends keyof ModelConfig>(key: Key, value: ModelConfig[Key]) {
        dispatchDraft({type: "change", key, value})
    }

    function changeTask(task: string) {
        dispatchDraft({type: "task", task})
    }

    function applyTemplate(template: ModelTemplate) {
        if (!optionsReady) return
        const next = modelDraftReducer(draft, {type: "template", template})
        dispatchDraft({type: "template", template})
        setError("")
        if (fieldInputProps(options, "timeColumn", next.config).required) setAdvanced(true)
    }

    const choices = {
        task: fieldChoices(options, "task", config),
        metric: fieldChoices(options, "metric", config),
        split: fieldChoices(options, "split", config),
        strategy: fieldChoices(options, "strategy", config),
        algorithms: fieldChoices(options, "algorithms", config),
    }
    const inputProps = (key: keyof ModelConfig) => fieldInputProps(options, key, config)

    function newTask(source?: ModelConfig, experiment?: Experiment) {
        setParent(experiment && session && !demo ? {...experiment, sessionId: session.id} : undefined)
        setOpenId(null)
        dispatchDraft({type: "reset", source})
        setError("", null);
        setTab("experiments");
        setSelectedId(0);
        setFilter("all")
    }

    function openTask(id: string) {
        setOpenId(id);
        setTab("experiments");
        setSelectedId(0);
        setFilter("all");
        setNotice("", id)
    }

    async function start(event: FormEvent) {
        event.preventDefault()
        if (launchLock.current) return
        if (!optionsReady || !config) {
            setError("配置选项尚未加载，请稍后重试。", null);
            return
        }
        launchLock.current = true;
        setStarting(true);
        setError("", null);
        setNotice("", null)
        let created: ModelSnapshot
        try {
            created = await controller.create({
                config, ...(parent ? {
                    parentSessionId: parent.sessionId,
                    parentExperimentId: parent.id
                } : {})
            })
            setOpenId(created.id);
            setTab("experiments");
            setSelectedId(0)
        } catch (reason) {
            setError(String(reason), null)
            return
        } finally {
            launchLock.current = false;
            setStarting(false)
        }
        await controller.run(created.id, undefined, event => setLiveLogs(previous => ({
            ...previous,
            [created.id]: appendModelLog(previous[created.id] ?? [], event)
        }))).catch(() => undefined)
    }

    async function stop() {
        if (!running || controller.isTaskStopping(running.id)) return
        try {
            const result = await controller.stop(running.id)
            if (result.stopped) setNotice("已发送停止请求，正在等待当前执行结束。", running.id)
        } catch {}
    }

    async function runIdleTask() {
        if (!session || controller.isTaskRunning(session.id)) return
        await controller.run(session.id).catch(() => undefined)
    }

    async function removeTask(id = openId) {
        if (!id || id === "demo" || controller.isTaskRunning(id)) return false
        setError("", id)
        try {
            await controller.remove(id)
            return true
        } catch (reason) {
            setError(String(reason), id)
            return false
        }
    }

    function download() {
        if (!currentConfig) return
        const text = `# ${currentConfig.name}\n\n${demo ? "演示任务：所有指标仅作界面示例。" : `状态：${session ? statusLabels[session.status] : "新建"}`}\n\n## 配置\n\n\`\`\`json\n${JSON.stringify(currentConfig, null, 2)}\n\`\`\`\n\n## 实验记录\n\n${experiments.map(item => `### 步骤 ${item.id} · ${item.title}\n\n${currentConfig.metric}: ${item.score}\n\n${item.plan}\n\n${item.result}`).join("\n\n")}\n\n## 执行输出\n\n${session?.output ?? "演示报告，不包含真实模型产物。"}`
        const url = URL.createObjectURL(new Blob([text], {type: "text/markdown;charset=utf-8"}))
        const link = document.createElement("a");
        link.href = url;
        link.download = `modeling-${demo ? "demo" : session?.id ?? "report"}.md`;
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
        setNotice("报告已导出为 Markdown。")
    }


    return {
        isTaskRunning: controller.isTaskRunning,
        sidebarWidth,
        setSidebarWidth,
        sidebarCollapsed,
        setSidebarCollapsed,
        openId,
        config,
        tab,
        setTab,
        setSelectedId,
        filter,
        setFilter,
        detailTab,
        setDetailTab,
        advanced,
        setAdvanced,
        search,
        setSearch,
        notice,
        setNotice,
        starting,
        stopping,
        parent,
        setParent,
        sessions,
        error,
        setError,
        demo,
        warnings,
        session,
        currentConfig,
        snapshot,
        experiments,
        best,
        selected,
        running,
        viewing,
        improvement,
        metricDirection,
        filtered,
        change,
        changeTask,
        applyTemplate,
        choices,
        inputProps,
        newTask,
        openTask,
        start,
        stop,
        download,
        busy,
        optionsReady,
        optionsError,
        refreshOptions,
        templates: options?.templates ?? [],
        runIdleTask,
        removeTask
    }
}
