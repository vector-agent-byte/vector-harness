import {useEffect, useLayoutEffect, useMemo, useRef, useState} from "react"
import type {ChatMessage} from "../../types.ts"
import {buildResearchLog, durationLabel, type ResearchLogItem} from "./activity.ts"

const statusLabels: Record<string, string> = {queued: "排队", running: "执行中", completed: "已完成", complete: "已完成", error: "失败", stopped: "已停止", interrupted: "执行中断", max_steps: "达到步数上限", unknown: "状态未知"}

export function ResearchLogEntry({item}: {item: ResearchLogItem}) {
    const [expanded, setExpanded] = useState(false)
    return <article className={`research-log-entry ${item.error ? "is-error" : ""}`}>
        <header className="research-log-entry-header">
            <strong>{item.title}</strong>
            {item.status && <span className={`research-log-state ${item.status}`}>{statusLabels[item.status] ?? item.status}</span>}
            {item.error && <span className="research-log-err">异常</span>}
        </header>
        {item.parent && <p className="research-log-parent" title={item.parent}>子任务 · {item.parent}</p>}
        <div className="research-log-timing">
            <time>{item.timestamp ? new Date(item.timestamp * 1000).toLocaleTimeString() : "时间未记录"}</time>
            {item.duration !== undefined && <span>耗时 {durationLabel(item.duration / 1000)}</span>}
        </div>
        <pre className="research-log-plain">{expanded ? item.content : item.content.slice(0, 400)}</pre>
        {item.content.length > 400 && <button type="button" className="research-log-expand" onClick={() => setExpanded(value => !value)}>{expanded ? "收起" : "展开记录"}</button>}
    </article>
}

export default function ResearchLogDrawer({messages, onClose}: {messages: ChatMessage[]; onClose: () => void}) {
    const [filter, setFilter] = useState("all")
    const [limit, setLimit] = useState(200)
    const [following, setFollowing] = useState(true)
    const body = useRef<HTMLDivElement>(null)
    const dialog = useRef<HTMLDivElement>(null)
    const close = useRef<HTMLButtonElement>(null)
    const onCloseRef = useRef(onClose)
    useEffect(() => {onCloseRef.current = onClose}, [onClose])
    const previousHeight = useRef<number | null>(null)
    const items = useMemo(() => buildResearchLog(messages), [messages])
    const filtered = items.filter(item => filter === "all" || filter === "errors" && item.error || item.scope === filter)
    const visible = filtered.slice(-limit)
    useEffect(() => {
        const previous = document.activeElement as HTMLElement | null
        close.current?.focus()
        const keydown = (event: KeyboardEvent) => {
            if (event.key === "Escape") onCloseRef.current()
            if (event.key === "Tab") {
                const controls = dialog.current?.querySelectorAll<HTMLElement>("button:not(:disabled), select")
                if (!controls?.length) return
                const first = controls[0], last = controls[controls.length - 1]
                if (event.shiftKey && document.activeElement === first) {event.preventDefault(); last.focus()}
                if (!event.shiftKey && document.activeElement === last) {event.preventDefault(); first.focus()}
            }
        }
        document.addEventListener("keydown", keydown)
        return () => {document.removeEventListener("keydown", keydown); if (previous?.isConnected) previous.focus()}
    }, [])
    useLayoutEffect(() => {
        if (!body.current) return
        if (previousHeight.current !== null) {
            body.current.scrollTop += body.current.scrollHeight - previousHeight.current
            previousHeight.current = null
        } else if (following) body.current.scrollTop = body.current.scrollHeight
    }, [items, limit, filter, following])
    return <>
        <div className="research-log-backdrop" onClick={onClose} aria-hidden="true" />
        <div className="research-log-drawer research-live-log" role="dialog" aria-modal="true" aria-labelledby="research-log-title" ref={dialog}>
            <header className="research-log-header">
                <strong id="research-log-title">阶段记录</strong>
                <span>{messages.length} 条主记录 · {items.filter(item => item.scope === "child").length} 条子任务活动</span>
                <button ref={close} type="button" className="research-log-close" aria-label="关闭阶段记录" onClick={onClose}>✕</button>
            </header>
            <div className="research-log-controls">
                <select aria-label="筛选阶段记录" value={filter} onChange={event => {setFilter(event.target.value); setLimit(200)}}>
                    <option value="all">全部记录</option><option value="main">主代理</option><option value="child">子任务</option><option value="errors">异常</option>
                </select>
                <button type="button" aria-pressed={following} onClick={() => setFollowing(value => !value)}>{following ? "✓ 跟随最新" : "跟随最新"}</button>
            </div>
            <div className="research-log-body" ref={body} onScroll={() => {
                if (body.current && body.current.scrollHeight - body.current.scrollTop - body.current.clientHeight > 60) setFollowing(false)
            }}>
                {filtered.length > limit && <button type="button" className="research-log-expand" onClick={() => {
                    previousHeight.current = body.current?.scrollHeight ?? null; setFollowing(false); setLimit(value => value + 200)
                }}>加载更早记录（剩余 {filtered.length - limit} 条）</button>}
                {!visible.length && <p className="research-log-empty">暂无匹配记录</p>}
                {visible.map(item => <ResearchLogEntry key={item.id} item={item} />)}
            </div>
        </div>
    </>
}
