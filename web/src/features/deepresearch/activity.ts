import type {ChatMessage} from "../../types.ts"
import type {RunRuntime} from "../tasks/runtime.ts"

export const phaseLabels: Record<string, string> = {
    starting: "准备下一步", waiting_model: "等待模型响应", generating: "模型正在生成",
    running_tools: "执行工具", waiting_children: "等待子任务", finished: "本轮执行已结束", unknown: "执行状态未知",
}

export function describeResearchActivity(runtime: RunRuntime | null | undefined, lastSyncedAt: number | null | undefined, syncError: string, now: number) {
    const end = runtime?.finished_at ?? (runtime?.worker_active ? now : null)
    const elapsed = runtime && end !== null ? Math.max(0, end - runtime.started_at) : null
    const silence = runtime?.last_activity_at && end !== null ? Math.max(0, end - runtime.last_activity_at) : null
    const offline = !!syncError || !!lastSyncedAt && now - lastSyncedAt > 15
    const level = offline ? "offline" : runtime?.worker_active && silence !== null && silence >= 180 ? "stale"
        : runtime?.worker_active && silence !== null && silence >= 90 ? "quiet" : "normal"
    return {elapsed, silence, level, phase: phaseLabels[runtime?.phase ?? "unknown"] ?? "执行中"}
}

export function durationLabel(seconds: number | null) {
    if (seconds === null || !Number.isFinite(seconds)) return "未知"
    const value = Math.max(0, Math.floor(seconds))
    return value >= 60 ? `${Math.floor(value / 60)} 分 ${value % 60} 秒` : `${value} 秒`
}

export type ResearchLogItem = {
    id: string; scope: "main" | "child"; title: string; content: string; status?: string;
    timestamp: number | null; duration?: number; error: boolean; parent?: string
}

export function buildResearchLog(messages: ChatMessage[]): ResearchLogItem[] {
    const items: ResearchLogItem[] = []
    const toolNames = new Map(messages.flatMap(message => (message.tool_calls ?? []).map(call => [call.id, call.name] as const)))
    const results = new Map(messages.filter(message => message.role === "tool" && message.tool_call_id).map(message => [message.tool_call_id, message]))
    messages.forEach((message, index) => {
        const content = [message.content, ...(message.tool_calls ?? []).map(call => `${call.name} ${JSON.stringify(call.args ?? {})}`)].filter(Boolean).join("\n")
        const shellError = message.role === "tool" && toolNames.get(message.tool_call_id ?? "") === "shell" && (message.content.startsWith("Error:") || /^exit_code=(?!0(?:\r?\n|$))/.test(message.content))
        items.push({id: `main-${index}`, scope: "main", title: `#${index + 1} · ${message.role === "assistant" ? "主代理" : message.role === "tool" ? "工具结果" : "用户"}`,
            content, timestamp: message.created_at, error: message.is_error || shellError})
        for (const call of message.tool_calls ?? []) {
            if (!call.child) continue
            const parent = typeof call.args?.task === "string" ? call.args.task.split("\n")[0].slice(0, 70) : "研究子任务"
            call.child.tools.forEach((tool, position) => items.push({
                id: `child-${call.id}-${tool.id ?? position}`, scope: "child", parent,
                title: tool.name, status: tool.status, timestamp: tool.finished_at ?? tool.started_at ?? tool.created_at ?? null,
                duration: tool.duration_ms, error: tool.status === "error",
                content: [JSON.stringify(tool.args ?? {}), tool.result].filter(Boolean).join("\n"),
            }))
            const failed = call.child.status === "error" || call.child.status === "max_steps"
            const result = results.get(call.id)
            if (call.child.text || failed || call.child.status === "interrupted") items.push({id: `child-${call.id}-summary`, scope: "child", parent,
                title: failed ? "子任务失败" : "子任务输出", content: call.child.text || result?.content || "子任务未返回正文，请检查连接或基于已有记录继续。",
                timestamp: result?.created_at ?? null, error: failed, status: call.child.status})
        }
    })
    return items.sort((left, right) => (left.timestamp ?? 0) - (right.timestamp ?? 0))
}
