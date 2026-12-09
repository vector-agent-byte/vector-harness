import type {KeyboardEvent} from "react"
import type {ResearchViewTab} from "./researchView.ts"

export default function ResearchWorkspaceTabs({tab, reportAvailable, running = false, onChange}: {
    tab: ResearchViewTab; reportAvailable: boolean; running?: boolean; onChange: (tab: ResearchViewTab) => void
}) {
    const tabs: {id: ResearchViewTab; disabled: boolean}[] = [
        {id: "process", disabled: false},
        {id: "report", disabled: !reportAvailable},
        {id: "artifacts", disabled: false},
        {id: "logs", disabled: false},
    ]
    const reportBadge = reportAvailable ? running ? "更新中" : "已生成" : running ? "研究中" : "未生成"
    const reportTitle = running
        ? reportAvailable ? "正在更新研究报告，可查看之前的报告" : "研究完成后可查看最终报告"
        : undefined

    function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return
        event.preventDefault()
        const enabled = tabs.filter(item => !item.disabled)
        const current = Math.max(0, enabled.findIndex(item => item.id === tab))
        const next = event.key === "Home" ? enabled[0]
            : event.key === "End" ? enabled[enabled.length - 1]
                : enabled[(current + (event.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length]
        onChange(next.id)
        document.getElementById(`research-${next.id}-tab`)?.focus()
    }

    return <div className="research-workspace-navigation">
        <div className="research-workspace-tabs" role="tablist" aria-label="研究内容">
            <button type="button" id="research-process-tab" role="tab" aria-controls="research-process-panel"
                aria-selected={tab === "process"} tabIndex={tab === "process" ? 0 : -1}
                onKeyDown={onKeyDown} onClick={() => onChange("process")}>研究过程</button>
            <button type="button" id="research-report-tab" role="tab" aria-controls="research-report-panel"
                aria-selected={tab === "report"} tabIndex={tab === "report" ? 0 : -1} disabled={!reportAvailable}
                title={reportTitle}
                onKeyDown={onKeyDown} onClick={() => onChange("report")}>
                研究报告 <span className={reportAvailable ? "research-report-badge is-ready" : "research-report-badge"}>{reportBadge}</span>
            </button>
            <button type="button" id="research-artifacts-tab" role="tab" aria-controls="research-artifacts-panel"
                aria-selected={tab === "artifacts"} tabIndex={tab === "artifacts" ? 0 : -1}
                onKeyDown={onKeyDown} onClick={() => onChange("artifacts")}>任务产物</button>
            <button type="button" id="research-logs-tab" role="tab" aria-controls="research-logs-panel"
                aria-selected={tab === "logs"} tabIndex={tab === "logs" ? 0 : -1}
                onKeyDown={onKeyDown} onClick={() => onChange("logs")}>执行日志</button>
        </div>
        {reportAvailable && tab === "process" && <div className="research-report-ready">
            <span role="status">{running ? "正在更新研究报告，可查看之前的报告" : "研究报告已生成"}</span>
            <button type="button" onClick={() => {onChange("report"); document.getElementById("research-report-tab")?.focus()}}>{running ? "查看报告" : "查看报告 →"}</button>
        </div>}
    </div>
}
