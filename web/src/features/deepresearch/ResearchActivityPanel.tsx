import {useEffect, useState} from "react"
import type {RunRuntime} from "../tasks/runtime.ts"
import {describeResearchActivity, durationLabel, phaseLabels} from "./activity.ts"

export default function ResearchActivityPanel({runtime, lastSyncedAt, syncError, onRefresh}: {
    runtime?: RunRuntime | null; lastSyncedAt?: number; syncError: string; onRefresh: () => void
}) {
    const [now, setNow] = useState(() => Date.now() / 1000)
    useEffect(() => {
        const timer = window.setInterval(() => setNow(Date.now() / 1000), 1000)
        return () => window.clearInterval(timer)
    }, [])
    const activity = describeResearchActivity(runtime, lastSyncedAt, syncError, now)
    const activeUnits = runtime?.units.filter(unit => unit.phase !== "finished") ?? []
    return <section className={`research-activity is-${activity.level}`} aria-label="研究运行状态">
        <div className="research-activity-heading">
            <strong>{activity.level === "offline" ? "连接异常 · 显示上次同步状态" : runtime?.stop_requested && runtime.worker_active ? "正在停止 · 等待工具清理" : activity.phase}</strong>
            <button type="button" className="research-log-btn" onClick={onRefresh}>刷新状态</button>
        </div>
        <div className="research-activity-metrics">
            <span>本轮耗时 <b>{durationLabel(activity.elapsed)}</b></span>
            <span>{runtime?.worker_active ? "最近活动距今" : "结束前无活动时长"} <b>{durationLabel(activity.silence)}</b></span>
            <span>成功同步 <b>{lastSyncedAt ? new Date(lastSyncedAt * 1000).toLocaleTimeString() : "等待同步"}</b></span>
        </div>
        {(activity.level === "quiet" || activity.level === "stale") && <p className="research-activity-warning" role="status">
            {activity.level === "stale" ? "长时间没有新活动。" : "较长时间没有新活动。"}可能正在等待模型或外部工具，不代表已经失败。可查看阶段记录，或停止后基于已有记录继续。
        </p>}
        {activity.level === "offline" && <p role="status">正在自动重试连接；不会重新启动研究。数据截至 {lastSyncedAt ? new Date(lastSyncedAt * 1000).toLocaleTimeString() : "未知"}。</p>}
        {!runtime?.run_id && <p className="research-activity-muted">暂无实时执行观测。历史记录不会补造活动时间；服务可连接不代表研究正在推进。</p>}
        {activeUnits.length > 0 && <ul className="research-activity-units">
            {activeUnits.map(unit => <li key={unit.id}>
                <span>{unit.origin === "child" ? `子任务 · ${unit.id.slice(-6)}` : "主代理"}</span>
                <strong>{phaseLabels[unit.phase] ?? unit.phase}</strong>
                {unit.active_tools.map(tool => <span className="research-activity-tool" key={tool.tool_call_id}>
                    {tool.name} · {durationLabel(Math.max(0, (activity.level === "offline" ? runtime?.observed_at ?? now : now) - tool.started_at))}
                </span>)}
            </li>)}
        </ul>}
    </section>
}
