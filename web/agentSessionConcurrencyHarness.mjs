import {readFileSync} from "node:fs"
import {createRequire, stripTypeScriptTypes} from "node:module"
import {dirname, resolve} from "node:path"
import {fileURLToPath} from "node:url"

const root = dirname(fileURLToPath(import.meta.url))
const require = createRequire(import.meta.url)
const same = (left, right) => left && right && left.length === right.length && left.every((value, index) => Object.is(value, right[index]))

export function deferred() {
    let resolvePromise
    let rejectPromise
    const promise = new Promise((resolve, reject) => {resolvePromise = resolve; rejectPromise = reject})
    return {promise, resolve: resolvePromise, reject: rejectPromise}
}

export function agentMessage(content, role = "assistant") {
    return {role, content, tool_calls: null, tool_call_id: null, is_error: false, created_at: 1}
}

export function agentSessionHarness() {
    const slots = []
    const effects = []
    const modules = new Map()
    const intervals = new Map()
    const storage = new Map()
    const handlers = new Map()
    const requests = []
    const streams = new Map()
    const running = new Set()
    const sessions = new Map(["a", "b", "c"].map(id => [id, {
        id, title: `${id} session`, mode: "react", skills: null,
        updated_at: 1, started_at: null, duration_ms: null,
    }]))
    const history = new Map([...sessions.keys()].map(id => [id, [agentMessage(`${id} history`)]]))
    let cursor = 0
    let dirty = false
    let disposed = false
    let value
    let intervalSequence = 0
    const originalGlobals = new Map(["window", "sessionStorage"].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
    globalThis.window = {
        setInterval(callback, delay) {const id = ++intervalSequence; intervals.set(id, {callback, delay}); return id},
        clearInterval(id) {intervals.delete(id)},
        addEventListener() {}, removeEventListener() {},
    }
    globalThis.sessionStorage = {
        getItem: key => storage.get(key) ?? null,
        setItem: (key, text) => storage.set(key, text),
        removeItem: key => storage.delete(key),
    }
    const react = {
        useState(initial) {
            const index = cursor++
            if (!(index in slots)) slots[index] = typeof initial === "function" ? initial() : initial
            return [slots[index], update => {
                const next = typeof update === "function" ? update(slots[index]) : update
                if (!Object.is(next, slots[index])) {slots[index] = next; dirty = true}
            }]
        },
        useRef(initial) {
            const index = cursor++
            return slots[index] ??= {current: initial}
        },
        useCallback(callback, deps) {
            const index = cursor++
            if (!same(slots[index]?.deps, deps)) slots[index] = {callback, deps}
            return slots[index].callback
        },
        useMemo(factory, deps) {
            const index = cursor++
            if (!same(slots[index]?.deps, deps)) slots[index] = {value: factory(), deps}
            return slots[index].value
        },
        useEffect(callback, deps) {
            const index = cursor++
            if (!same(slots[index]?.deps, deps)) {
                const cleanup = slots[index]?.cleanup
                slots[index] = {deps}
                effects.push(() => {cleanup?.(); slots[index].cleanup = callback()})
            }
        },
    }
    react.useLayoutEffect = react.useEffect
    react.useReducer = (reducer, initial) => {
        const [state, setState] = react.useState(initial)
        return [state, action => setState(previous => reducer(previous, action))]
    }
    const detail = id => ({...sessions.get(id), messages: history.get(id) ?? [], warnings: [], runner_chain: "react", subagents: false})
    const defaults = {
        listSessions: () => Response.json({sessions: [...sessions.values()], running_ids: [...running], running_id: [...running][0] ?? null, model: "test"}),
        session: id => Response.json(detail(id)),
        skills: () => Response.json({skills: [{name: "alpha", description: "Alpha skill"}]}),
        createSession: () => {
            const id = `created-${sessions.size}`
            sessions.set(id, {...sessions.get("a"), id, title: "new session"})
            history.set(id, [])
            return Response.json({id}, {status: 201})
        },
        deleteSession: id => {sessions.delete(id); history.delete(id); return Response.json({deleted: true})},
        setMode: (id, mode) => {sessions.set(id, {...sessions.get(id), mode}); return Response.json({mode})},
        setSkills: (id, skills) => {sessions.set(id, {...sessions.get(id), skills}); return Response.json({skills})},
        stopSession: () => Response.json({stopped: true}),
        sendMessage: (id, text) => {
            history.set(id, [...history.get(id) ?? [], agentMessage(text, "user")])
            running.add(id)
            return new Response(new ReadableStream({start(controller) {streams.set(id, controller)}}), {
                headers: {"Content-Type": "text/event-stream"},
            })
        },
    }
    const api = Object.fromEntries(Object.keys(defaults).map(method => [method, async (...args) => {
        requests.push({method, args})
        return (handlers.get(method) ?? defaults[method])(...args)
    }]))
    function load(path) {
        if (modules.has(path)) return modules.get(path)
        if (path === resolve(root, "src/features/agent/api.ts")) return {
            agentRequests: api, readEventStream: load(resolve(root, "src/api.ts")).readEventStream,
        }
        const exports = {}
        modules.set(path, exports)
        const names = []
        const code = stripTypeScriptTypes(readFileSync(path, "utf8"))
            .replace(/import\s*\{([^}]+)\}\s*from\s*(["'][^"']+["'])/g, (_, bindings, source) => `const {${bindings.replace(/\bas\b/g, ":")}} = require(${source})`)
            .replace(/export\s+(async\s+)?(function|const|class)\s+(\w+)/g, (_, asynchronous, kind, name) => {
                names.push(name)
                return `${asynchronous ?? ""}${kind} ${name}`
            })
        new Function("require", "exports", `${code}\nObject.assign(exports, {${names.join(",")}})`)(specifier =>
            specifier === "react" ? react : specifier.startsWith(".") ? load(resolve(dirname(path), specifier)) : require(specifier), exports)
        return exports
    }
    const hook = load(resolve(root, "src/features/agent/useAgentSession.ts")).useAgentSession
    const render = () => {
        dirty = false
        cursor = 0
        value = hook(false)
        effects.splice(0).forEach(effect => effect())
    }
    const flush = async () => {
        for (let turn = 0; turn < 60; turn++) {
            await Promise.resolve()
            if (dirty && !disposed) render()
        }
    }
    const emit = (id, event) => streams.get(id).enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`))
    render()
    return {
        get value() {return value}, requests, sessions, history, running, streams, defaults, detail, flush, emit,
        setHandler(method, handler) {handlers.set(method, handler)},
        async select(id) {await value.selectSession(id); await flush()},
        async send(text) {value.sendText(text); await flush()},
        async poll() {intervals.forEach(({callback, delay}) => {if (delay === 1000) callback()}); await flush()},
        finish(id, text = `${id} finished`, status = "complete") {
            history.set(id, [...history.get(id) ?? [], agentMessage(text)])
            running.delete(id)
            emit(id, {kind: "run_result", text, status})
            streams.get(id).close()
            streams.delete(id)
        },
        async dispose() {
            disposed = true
            slots.forEach(slot => slot?.cleanup?.())
            streams.forEach(controller => {try {controller.close()} catch {}})
            streams.clear()
            await flush()
            originalGlobals.forEach((descriptor, key) => {
                if (descriptor) Object.defineProperty(globalThis, key, descriptor)
                else delete globalThis[key]
            })
        },
    }
}
