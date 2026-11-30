import assert from "node:assert/strict"
import {test} from "node:test"
import {RunConnections, runRequest} from "./src/runTransport.ts"

function browserLocks() {
  const held = new Set<string>()
  return {request: async (name: string, _options: object, callback: (lock: object | null) => unknown) => {
    if (held.has(name)) return callback(null)
    held.add(name)
    try {return await callback({name})} finally {held.delete(name)}
  }} as LockManager
}

test("excess runs use async acceptance instead of waiting for browser connections", async () => {
  const connections = new RunConnections(browserLocks(), 2)
  const requests: RequestInit[] = []
  const transport: typeof fetch = async (_url, init) => {
    requests.push(init!)
    if (new Headers(init?.headers).get("Prefer") === "respond-async") {
      return new Response('{"accepted":true}', {status: 202})
    }
    return new Response(new ReadableStream(), {headers: {"Content-Type": "text/event-stream"}})
  }
  const first = await runRequest("/first", {method: "POST"}, transport, connections)
  const second = await runRequest("/second", {method: "POST"}, transport, connections)
  const third = await runRequest("/third", {method: "POST"}, transport, connections)
  assert.equal(third.status, 202)
  assert.equal(new Headers(requests[2].headers).get("Prefer"), "respond-async")
  await first.body!.cancel()
  await new Promise(resolve => setImmediate(resolve))
  const fourth = await runRequest("/fourth", {method: "POST"}, transport, connections)
  assert.equal(fourth.status, 200)
  await second.body!.cancel()
  await fourth.body!.cancel()
})

test("failed requests and consumed streams release only their own observation slot", async () => {
  const connections = new RunConnections(browserLocks(), 1)
  await assert.rejects(runRequest("/failed", {}, async () => {throw new Error("offline")}, connections), /offline/)
  const transport: typeof fetch = async () => new Response('data: {"kind":"run_result"}\n\n', {headers: {"Content-Type": "text/event-stream"}})
  const response = await runRequest("/complete", {}, transport, connections)
  await response.text()
  await new Promise(resolve => setImmediate(resolve))
  const release = await connections.acquire()
  assert.ok(release)
  release()
  release()
  await new Promise(resolve => setImmediate(resolve))
  const next = await connections.acquire()
  assert.ok(next)
  assert.equal(await connections.acquire(), null)
  next()
})

test("Web Locks observation slots are shared across browser tabs without queuing runs", async () => {
  const locks = browserLocks()
  const firstTab = new RunConnections(locks, 1)
  const secondTab = new RunConnections(locks, 1)
  const release = await firstTab.acquire()
  assert.ok(release)
  assert.equal(await secondTab.acquire(), null)
  release()
  await new Promise(resolve => setImmediate(resolve))
  const next = await secondTab.acquire()
  assert.ok(next)
  next()
})

test("browsers without Web Locks use detached runs so multiple tabs cannot exhaust connections", async () => {
  const firstTab = new RunConnections()
  const secondTab = new RunConnections()
  assert.equal(await firstTab.acquire(), null)
  assert.equal(await secondTab.acquire(), null)
})
