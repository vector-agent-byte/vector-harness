import {useCallback, useEffect, useRef, useState} from "react"
import {mergeRuntime, type RunRuntime} from "./runtime.ts"
import {taskApi, TaskHttpError} from "./api.ts"
import type {TaskBase, TaskCreate, TaskDetail, TaskKind} from "./api.ts"
import {importLegacy} from "./legacy.ts"
import type {StreamEvent} from "../../types.ts"

export function useTasks<Task extends TaskBase>(kind: TaskKind, selectedId: string | null) {
    const [api] = useState(() => taskApi<Task>(kind))
    const [tasks, setTasks] = useState<Task[]>([])
    const [details, setDetails] = useState<Record<string, TaskDetail<Task>>>({})
    const [errors, setErrors] = useState<Record<string, string>>({})
    const [streamingIds, setStreamingIds] = useState<ReadonlySet<string>>(new Set())
    const [runningIds, setRunningIds] = useState<ReadonlySet<string>>(new Set())
    const [stoppingRuns, setStoppingRuns] = useState<Record<string, string | null>>({})
    const [loaded, setLoaded] = useState(false)
    const [lastSyncedAt, setLastSyncedAt] = useState<Record<string, number>>({})
    const [syncErrors, setSyncErrors] = useState<Record<string, string>>({})
    const [listError, setListError] = useState("")
    const active = useRef(false)
    const streams = useRef(new Map<string, AbortController>())
    const stopRequests = useRef(new Map<string, Promise<{stopped: boolean}>>())
    const revisions = useRef(new Map<string, number>())
    const generations = useRef(new Map<string, number>())
    const listGeneration = useRef(0)
    const knownIds = useRef(new Set<string>())
    const removedIds = useRef(new Set<string>())
    const current = useRef({tasks, selectedId, runningIds})
    current.current = {tasks, selectedId, runningIds}
    const setError = useCallback((message: string, id: string | null = selectedId) => {
        setErrors(previous => ({...previous, [id ?? ""]: message}))
    }, [selectedId])
    const isTaskRunning = (id: string) => streams.current.has(id) || stopRequests.current.has(id) || current.current.runningIds.has(id) || current.current.tasks.some(task => task.id === id && task.status === "running")
    const isTaskStopping = (id: string) => isTaskRunning(id) && (stopRequests.current.has(id) || id in stoppingRuns && stoppingRuns[id] === (details[id]?.runtime?.run_id ?? null) || details[id]?.runtime?.stop_requested === true)

    const mergeTask = useCallback((task: Task) => {
        if (removedIds.current.has(task.id)) return
        knownIds.current.add(task.id)
        setTasks(previous => previous.some(item => item.id === task.id) ? previous.map(item => item.id === task.id ? {...item, ...task} : item) : [task, ...previous])
    }, [])

    const forgetTask = useCallback((id: string) => {
        listGeneration.current += 1
        removedIds.current.add(id)
        knownIds.current.delete(id)
        generations.current.set(id, (generations.current.get(id) ?? 0) + 1)
        revisions.current.delete(id)
        setTasks(previous => previous.filter(task => task.id !== id))
        setDetails(previous => {
            const next = {...previous}
            delete next[id]
            return next
        })
        setRunningIds(previous => {const next = new Set(previous); next.delete(id); return next})
        setErrors(previous => {const next = {...previous}; delete next[id]; return next})
        setStoppingRuns(previous => {const next = {...previous}; delete next[id]; return next})
        setLastSyncedAt(previous => {const next = {...previous}; delete next[id]; return next})
        setSyncErrors(previous => {const next = {...previous}; delete next[id]; return next})
    }, [])

    const reload = useCallback(async (id: string) => {
        if (removedIds.current.has(id)) return null
        const generation = (generations.current.get(id) ?? 0) + 1
        generations.current.set(id, generation)
        let detail: TaskDetail<Task>
        try {
            detail = await api.detail(id)
        } catch (reason) {
            if (!active.current || generations.current.get(id) !== generation) return null
            if (reason instanceof TaskHttpError && reason.status === 404) {
                forgetTask(id)
                return null
            }
            setSyncErrors(previous => ({...previous, [id]: String(reason)}))
            if (current.current.selectedId === id || streams.current.has(id) || current.current.tasks.some(task => task.id === id && task.status === "running")) throw reason
            return null
        }
        if (active.current && !removedIds.current.has(id) && generations.current.get(id) === generation && (detail.task.revision === undefined || detail.task.revision >= (revisions.current.get(id) ?? -1))) {
            if (detail.task.revision !== undefined) revisions.current.set(id, detail.task.revision)
            mergeTask(detail.task)
            setDetails(previous => ({...previous, [id]: {...detail, runtime: mergeRuntime(previous[id]?.runtime, detail.runtime)}}))
            setLastSyncedAt(previous => ({...previous, [id]: Date.now() / 1000}))
            setSyncErrors(previous => ({...previous, [id]: ""}))
        }
        return detail
    }, [api, mergeTask, forgetTask])

    const refresh = useCallback(async () => {
        const generation = ++listGeneration.current
        let list: Awaited<ReturnType<typeof api.list>>
        try {
            list = await api.list()
        } catch (reason) {
            if (active.current && generation === listGeneration.current) {
                setListError(String(reason))
                throw reason
            }
            return
        }
        if (!active.current || generation !== listGeneration.current) return
        setListError("")
        const listedIds = new Set(list.tasks.map(task => task.id))
        for (const id of new Set([...knownIds.current, ...generations.current.keys()])) {
            if (!listedIds.has(id) && !removedIds.current.has(id)) forgetTask(id)
        }
        for (const task of list.tasks) {
            removedIds.current.delete(task.id)
            if (task.revision !== undefined && task.revision > (revisions.current.get(task.id) ?? -1)) revisions.current.set(task.id, task.revision)
        }
        knownIds.current = listedIds
        setLoaded(true)
        setRunningIds(new Set(list.running_ids.filter(id => listedIds.has(id))))
        setTasks(previous => list.tasks.map(task => {
            const existing = previous.find(item => item.id === task.id)
            return task.revision !== undefined && task.revision < (existing?.revision ?? -1) ? existing! : {...existing, ...task}
        }))
        const ids = new Set([current.current.selectedId, ...streams.current.keys(), ...list.running_ids, ...list.tasks.filter(task => task.status === "running").map(task => task.id), ...current.current.tasks.filter(task => task.status === "running").map(task => task.id)].filter((id): id is string => !!id && listedIds.has(id)))
        await Promise.all([...ids].map(id => reload(id).catch(() => undefined)))
    }, [api, reload, forgetTask])

    useEffect(() => {
        active.current = true
        let cancelled = false
        let refreshing = false
        const sync = async () => {
            if (refreshing || cancelled) return
            refreshing = true
            try {
                await refresh()
            } catch {
            } finally {
                refreshing = false
            }
        }
        void (async () => {
            try {
                await importLegacy(kind, localStorage)
            } finally {
                if (!cancelled) await sync()
            }
        })().catch(() => undefined)
        const timer = window.setInterval(() => void sync(), 3000)
        const controllers = streams.current
        return () => {
            cancelled = true;
            active.current = false;
            listGeneration.current += 1;
            generations.current.forEach((generation, id) => generations.current.set(id, generation + 1));
            clearInterval(timer);
            controllers.forEach(controller => controller.abort())
        }
    }, [kind, refresh])

    useEffect(() => {
        let cancelled = false
        if (selectedId && selectedId !== "demo") void reload(selectedId).catch(reason => {
            if (active.current && !cancelled && current.current.selectedId === selectedId) setSyncErrors(previous => ({...previous, [selectedId]: String(reason)}))
        })
        return () => {cancelled = true}
    }, [selectedId, reload])

    const run = async (id: string, text?: string, onEvent?: (event: StreamEvent) => void) => {
        if (isTaskRunning(id)) throw new Error("此任务正在运行或提交。")
        setError("", id)
        setStoppingRuns(previous => {const next = {...previous}; delete next[id]; return next})
        const controller = new AbortController()
        streams.current.set(id, controller)
        setStreamingIds(new Set(streams.current.keys()))
        revisions.current.delete(id)
        const receive = (event: StreamEvent) => {
            if (!active.current || removedIds.current.has(id) || streams.current.get(id) !== controller) return
            if (typeof event.session_id === "string" && event.session_id !== id) return
            if (event.kind === "error" && typeof event.text === "string") setError(event.text, id)
            if (event.kind === "runtime_update" && event.session_id === id && event.runtime && typeof event.runtime === "object") {
                setDetails(previous => previous[id] ? {...previous, [id]: {...previous[id], runtime: mergeRuntime(previous[id].runtime, event.runtime as RunRuntime)}} : previous)
            }
            if (event.kind === "task_snapshot" && event.task && typeof event.task === "object") {
                const task = event.task as Task
                const revision = typeof event.revision === "number" ? event.revision : 0
                if (task.id === id && revision > (revisions.current.get(id) ?? -1)) {
                    revisions.current.set(id, revision)
                    generations.current.set(id, (generations.current.get(id) ?? 0) + 1)
                    mergeTask({...task, revision})
                    setDetails(previous => ({
                        ...previous,
                        [id]: {...(previous[id] ?? {messages: [], warnings: []}), task}
                    }))
                }
            }
            onEvent?.(event)
        }
        try {
            if (text === undefined) await api.run(id, receive, controller.signal)
            else await api.message(id, text, receive, controller.signal)
        } catch (reason) {
            if (active.current && !removedIds.current.has(id)) setError(String(reason), id)
            throw reason
        } finally {
            if (active.current) {
                await reload(id).catch(() => undefined)
            }
            if (streams.current.get(id) === controller) streams.current.delete(id)
            if (active.current) {
                setStreamingIds(new Set(streams.current.keys()))
                void refresh().catch(() => undefined)
            }
        }
    }

    return {
        tasks: tasks.map(task => isTaskRunning(task.id) ? {...task, status: "running" as const} : task),
        details, error: errors[selectedId ?? ""] ?? "", setError, streamingIds, runningIds, isTaskRunning, isTaskStopping,
        loaded, reload, refresh, run, lastSyncedAt, syncErrors, listError,
        create: async (body: TaskCreate<Task>) => {
            const task = await api.create(body);
            listGeneration.current += 1;
            removedIds.current.delete(task.id);
            mergeTask(task);
            return task
        },
        stop: (id: string) => {
            const pending = stopRequests.current.get(id)
            if (pending) return pending
            setError("", id)
            setStoppingRuns(previous => ({...previous, [id]: details[id]?.runtime?.run_id ?? null}))
            const request = (async () => {
                try {
                    const result = await api.stop(id)
                    if (!result.stopped) {
                        setStoppingRuns(previous => {const next = {...previous}; delete next[id]; return next})
                        setError("停止请求未被接受，任务可能尚未启动或已经结束。请刷新状态后重试。", id)
                    }
                    await reload(id).catch(() => undefined)
                    return result
                } catch (reason) {
                    setStoppingRuns(previous => {const next = {...previous}; delete next[id]; return next})
                    setError(String(reason), id)
                    throw reason
                } finally {
                    stopRequests.current.delete(id)
                    setStoppingRuns(previous => ({...previous}))
                }
            })()
            stopRequests.current.set(id, request)
            return request
        },
        remove: async (id: string) => {
            if (isTaskRunning(id)) throw new Error("请等待此任务运行结束后删除。")
            try {await api.remove(id)} catch (reason) {
                if (!(reason instanceof TaskHttpError && reason.status === 404)) throw reason
            }
            forgetTask(id)
        },
    }
}
