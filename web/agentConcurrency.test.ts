import assert from "node:assert/strict"
import {test} from "node:test"
import {AgentStreams, applyAgentEvent} from "./src/features/agent/streams.ts"

test("different sessions can stream together and completion only releases its own session", () => {
  const streams = new AgentStreams()
  const first = streams.begin("first")!
  const second = streams.begin("second")!
  assert.ok(first)
  assert.ok(second)
  assert.equal(streams.begin("first"), null)
  assert.deepEqual(streams.activeIds(), ["first", "second"])
  streams.finish("first", first)
  assert.deepEqual(streams.activeIds(), ["second"])
  const continued = streams.begin("first")!
  streams.finish("first", first)
  assert.equal(streams.get("first"), continued)
  assert.deepEqual(streams.activeIds(), ["first", "second"])
})

test("interleaved text, tool boundaries and child events keep independent state", () => {
  const streams = new AgentStreams()
  const first = streams.begin("first")!
  const second = streams.begin("second")!
  applyAgentEvent(first, {kind: "text_delta", text: "first text"})
  applyAgentEvent(second, {kind: "text_delta", text: "second text"})
  applyAgentEvent(first, {kind: "tool_call_end", name: "read_file", arguments: {path: "one"}})
  assert.equal(first.pendingTools, 1)
  assert.equal(second.pendingTools, 0)
  assert.equal(applyAgentEvent(first, {kind: "tool_result"}), true)
  applyAgentEvent(second, {kind: "text_delta", text: " more"})
  applyAgentEvent(first, {kind: "text_delta", text: "after tool"})
  applyAgentEvent(first, {kind: "thinking_delta", text: "child", origin: "child"})
  assert.equal(first.live.text, "after tool")
  assert.equal(second.live.text, "second text more")
  assert.equal(second.lastOrigin, "")
  assert.equal(first.lastOrigin, "child")
})
