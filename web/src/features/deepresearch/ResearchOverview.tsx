import {useEffect, useState} from "react"
import type {RunRuntime} from "../tasks/runtime.ts"
import {describeResearchActivity, durationLabel} from "./activity.ts"

export default function ResearchOverview({progress, runtime, running, reportAvailable, statusLabel, syncError, lastSyncedAt}: {
    progress: {done: number; total: number}; runtime?: RunRuntime | null; running: boolean;
    reportAvailable: boolean; statusLabel: string; syncError: string; lastSyncedAt?: number
}) {
    const [now, setNow] = useState(() => Date.now() / 1000)
    useEffect(() => {
        if (!running) return
        const timer = window.setInterval(() => setNow(Date.now() / 1000), 1000)
        return () => window.clearInterval(timer)
    }, [running])
    const currentRuntime = running && !runtime?.worker_active ? null : runtime
    const offline = Boolean(syncError) || Boolean(lastSyncedAt && now - lastSyncedAt > 15)
    const observedAt = offline ? currentRuntime?.observed_at ?? now : now
    const activity = describeResearchActivity(currentRuntime, lastSyncedAt, syncError, observedAt)
    const phase = running ? currentRuntime?.stop_requested ? "正在停止" : currentRuntime ? activity.phase : "准备研究" : statusLabel
    const reportReady = reportAvailable && !running
    return <section className="research-overview" aria-label="研究概览">
        <div><span>任务进度</span><strong className="research-overview-score">{progress.done}<small>/ {progress.total} 个任务</small></strong></div>
        <div><span>研究阶段</span><strong className="research-overview-text">{phase}</strong></div>
        <div><span>本轮耗时{offline && <small> · 连接异常，最后观测</small>}</span><strong className="research-overview-time">{durationLabel(activity.elapsed)}</strong></div>
        <div><span>研究报告</span><strong className={`research-overview-text${reportReady ? " is-ready" : ""}`}>{reportReady ? "已生成" : running ? "研究中" : "未生成"}</strong></div>
    </section>
}
