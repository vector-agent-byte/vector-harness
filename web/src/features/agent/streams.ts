import {updateChildren} from "../../children.ts"
import type {LiveTurn, StreamEvent} from "../../types.ts"

export type AgentTurn = {
  active: boolean
  live: LiveTurn
  pendingTools: number
  resetLive: boolean
  lastOrigin: string
  status: string | null
  error: string | null
  rejectedText: string | null
}

export class AgentStreams {
  private turns = new Map<string, AgentTurn>()

  get(id: string | null) {
    return id ? this.turns.get(id) : undefined
  }

  begin(id: string): AgentTurn | null {
    if (this.get(id)?.active) return null
    const turn: AgentTurn = {
      active: true, live: {thinking: "", text: "", tools: [], children: []},
      pendingTools: 0, resetLive: false, lastOrigin: "", status: null, error: null, rejectedText: null,
    }
    this.turns.set(id, turn)
    return turn
  }

  finish(id: string, turn: AgentTurn) {
    if (this.get(id) === turn) turn.active = false
  }

  remove(id: string) {
    this.turns.delete(id)
  }

  activeIds() {
    return [...this.turns].filter(([, turn]) => turn.active).map(([id]) => id)
  }
}

export function applyAgentEvent(turn: AgentTurn, event: StreamEvent): boolean {
  turn.live = {...turn.live, children: updateChildren(turn.live.children, event)}
  if (event.origin === "child") {
    turn.lastOrigin = "child"
    return false
  }
  if ((event.kind === "text_delta" || event.kind === "thinking_delta") && typeof event.text === "string") {
    if (turn.resetLive) {
      turn.resetLive = false
      turn.live = {thinking: "", text: "", tools: [], children: turn.live.children}
    }
    turn.lastOrigin = ""
    const field = event.kind === "text_delta" ? "text" : "thinking"
    turn.live = {...turn.live, [field]: turn.live[field] + event.text}
  } else if (event.kind === "tool_call_end" && typeof event.name === "string") {
    turn.pendingTools += 1
    turn.lastOrigin = ""
    const args = event.arguments && typeof event.arguments === "object" ? event.arguments as Record<string, unknown> : null
    turn.live = {...turn.live, tools: [...turn.live.tools, {name: event.name, args}]}
  } else if (event.kind === "tool_result") {
    turn.pendingTools = Math.max(0, turn.pendingTools - 1)
    if (turn.pendingTools === 0) {
      turn.resetLive = true
      return true
    }
  }
  return false
}
