export type RuntimeTool = {tool_call_id: string; name: string; started_at: number}
export type RuntimeUnit = {id: string; origin: string; parent_tool_call_id: string; phase: string; last_activity_at: number; active_tools: RuntimeTool[]}
export type RunRuntime = {
    run_id: string | null
    sequence: number
    started_at: number
    observed_at: number
    last_activity_at: number | null
    finished_at: number | null
    worker_active: boolean
    stop_requested: boolean
    phase: string
    units: RuntimeUnit[]
}

export function mergeRuntime(previous: RunRuntime | null | undefined, next: RunRuntime | null | undefined) {
    if (!previous) return next
    if (!next) return previous
    if (next.started_at < previous.started_at) return previous
    if (next.run_id === previous.run_id && next.sequence < previous.sequence) return previous
    return next
}
