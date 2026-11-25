import {useEffect, useState} from "react"
import type {RunRuntime} from "../tasks/runtime.ts"
import {describeResearchActivity, durationLabel, phaseLabels} from "./activity.ts"

export default function ResearchActivityPanel({runtime, lastSyncedAt, syncError, onRefresh, progress, running, statusLabel}: {
    runtime?: RunRuntime | null; lastSyncedAt?: number; syncError: string; onRefresh: () => void;
    progress: {done: number; total: number}; running: boolean; statusLabel: string
}) {
    const [now, setNow] = useState(() => Date.now() / 1000)
    useEffect(() => {
        const timer = window.setInterval(() => setNow(Date.now() / 1000), 1000)
        return () => window.clearInterval(timer)
    }, [])
    const currentRuntime = running && !runtime?.worker_active ? null : runtime
    const activity = describeResearchActivity(currentRuntime, lastSyncedAt, syncError, now)
    const observedAt = activity.level === "offline" ? currentRuntime?.observed_at ?? now : now
    const elapsed = describeResearchActivity(currentRuntime, lastSyncedAt, syncError, observedAt).elapsed
    const phase = running ? currentRuntime?.stop_requested ? "正在停止" : currentRuntime ? activity.phase : "准备研究" : statusLabel
    const activeUnits = currentRuntime?.worker_active ? currentRuntime.units.filter(unit => unit.phase !== "finished") : []
    return <section className={`research-activity research-workspace-summary is-${activity.level}${running ? "" : " is-compact"}`} aria-label="研究运行状态">
        <div className="research-summary-grid">
            <div><span>任务进度</span><strong className="research-summary-progress">{progress.done}<small>/ {progress.total} 个任务</small></strong></div>
            <div><span>运行状态</span><strong className="research-summary-phase">{activity.level === "offline" ? "连接异常" : phase}</strong></div>
            <div><span>本轮耗时{activity.level === "offline" && <small> · 最后观测</small>}</span><strong>{durationLabel(elapsed)}</strong></div>
            <div><span className="research-summary-sync">最近同步<button type="button" className="research-summary-refresh" onClick={onRefresh}>刷新状态</button></span>
                <strong>{lastSyncedAt ? new Date(lastSyncedAt * 1000).toLocaleTimeString() : "等待同步"}</strong></div>
        </div>
        {(activity.level === "quiet" || activity.level === "stale") && <p className="research-activity-warning" role="status">
            {activity.level === "stale" ? "长时间没有新活动。" : "较长时间没有新活动。"}可能正在等待模型或工具，可查看阶段记录。
        </p>}
        {activity.level === "offline" && <p role="status">连接异常，显示上次同步数据，正在自动重连。</p>}
        {activeUnits.length > 0 && <details className="research-activity-details"><summary>运行详情 · {activeUnits.length} 个活动任务</summary><ul className="research-activity-units">
            {activeUnits.map(unit => <li key={unit.id}>
                <span>{unit.origin === "child" ? `子任务 · ${unit.id.slice(-6)}` : "主代理"}</span>
                <strong>{phaseLabels[unit.phase] ?? unit.phase}</strong>
                {unit.active_tools.map(tool => <span className="research-activity-tool" key={tool.tool_call_id}>
                    {tool.name} · {durationLabel(Math.max(0, observedAt - tool.started_at))}
                </span>)}
            </li>)}
        </ul></details>}
    </section>
}
