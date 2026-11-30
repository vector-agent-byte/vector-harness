import {readFileSync} from "node:fs"
import {createRequire, stripTypeScriptTypes} from "node:module"
import {dirname, resolve} from "node:path"
import {fileURLToPath} from "node:url"
import {serverOptions} from "./fixtures/modelOptions.ts"

const require = createRequire(import.meta.url)
const root = dirname(fileURLToPath(import.meta.url))
const same = (left, right) => left && right && left.length === right.length && left.every((value, index) => Object.is(value, right[index]))

export function researchHarness(modulePath, exportName, initialTasks = [], args = []) {
    const slots = []
    const effects = []
    const modules = new Map()
    const storage = new Map()
    const pending = new Map()
    const stops = []
    const creates = []
    const removed = []
    const tasks = new Map(initialTasks.map(task => [task.id, task]))
    let index = 0
    let dirty = false
    let value
    let props = args
    let stopHandler = async () => ({stopped: true})
    let listHandler
    let detailHandler
    const react = {
        useState(initial) {
            const position = index++
            if (!(position in slots)) slots[position] = typeof initial === "function" ? initial() : initial
            return [slots[position], update => {
                const next = typeof update === "function" ? update(slots[position]) : update
                if (!Object.is(next, slots[position])) {slots[position] = next; dirty = true}
            }]
        },
        useRef(initial) {
            const position = index++
            return slots[position] ??= {current: initial}
        },
        useCallback(callback, deps) {
            const position = index++
            if (!same(slots[position]?.deps, deps)) slots[position] = {callback, deps}
            return slots[position].callback
        },
        useEffect(callback, deps) {
            const position = index++
            if (!same(slots[position]?.deps, deps)) {
                slots[position]?.cleanup?.()
                slots[position] = {deps}
                effects.push(() => {slots[position].cleanup = callback()})
            }
        },
        useReducer(reducer, initial) {
            const [state, setState] = react.useState(initial)
            return [state, action => setState(previous => reducer(previous, action))]
        },
    }
    react.useLayoutEffect = react.useEffect
    const begin = (id, text, receive, signal) => new Promise((resolveRun, rejectRun) => {
        pending.set(id, {text, receive, signal, resolve: resolveRun, reject: rejectRun})
    })
    const api = {
        list: async () => listHandler ? listHandler() : ({tasks: [...tasks.values()].map(task => ({...task})), running_id: "foreign-session", running_ids: [...tasks.values()].filter(task => task.status === "running").map(task => task.id)}),
        detail: async id => detailHandler ? detailHandler(id) : ({task: {...tasks.get(id)}, messages: [], warnings: []}),
        create: async body => {
            creates.push(body)
            const task = researchTask(`created-${creates.length}`, "idle", body.config ? "autoresearch" : "deepresearch")
            tasks.set(task.id, {...task, ...body})
            return tasks.get(task.id)
        },
        run: (id, receive, signal) => begin(id, undefined, receive, signal),
        message: (id, text, receive, signal) => begin(id, text, receive, signal),
        stop: async id => {stops.push(id); return stopHandler(id)},
        remove: async id => {removed.push(id); tasks.delete(id)},
    }
    globalThis.window = {setInterval: () => 0, addEventListener() {}, removeEventListener() {}}
    globalThis.localStorage = {getItem: key => storage.get(key) ?? null, setItem: (key, entry) => storage.set(key, entry), removeItem: key => storage.delete(key)}
    globalThis.document = {body: {}}
    function load(path) {
        if (modules.has(path)) return modules.get(path)
        if (path.endsWith("/api.ts") || path.endsWith("\\api.ts")) return {taskApi: () => api, requestJson: async () => serverOptions, TaskHttpError: class extends Error {}}
        if (path.endsWith("legacy.ts")) return {importLegacy: async () => {}}
        if (path.endsWith(".css")) return {}
        const exports = {}
        modules.set(path, exports)
        const names = []
        const code = stripTypeScriptTypes(readFileSync(path, "utf8"))
            .replace(/import\s*\{([^}]+)\}\s*from\s*(["'][^"']+["'])/g, (_, bindings, source) => `const {${bindings.replace(/\bas\b/g, ":")}} = require(${source})`)
            .replace(/export\s+(function|const|class)\s+(\w+)/g, (_, kind, name) => {names.push(name); return `${kind} ${name}`})
        new Function("require", "exports", `${code}\nObject.assign(exports, {${names.join(",")}})`)(specifier => specifier === "react" ? react : specifier === "react-dom" ? {createPortal: child => child} : specifier.startsWith(".") ? load(resolve(dirname(path), specifier)) : require(specifier), exports)
        return exports
    }
    const hook = load(resolve(root, modulePath))[exportName]
    const render = () => {
        dirty = false
        index = 0
        value = hook(...props)
        effects.splice(0).forEach(effect => effect())
    }
    render()
    return {
        get value() {return value}, tasks, pending, stops, creates, removed,
        setStopHandler(handler) {stopHandler = handler},
        setListHandler(handler) {listHandler = handler},
        setDetailHandler(handler) {detailHandler = handler},
        select(...next) {props = next; render()},
        async flush() {
            for (let turn = 0; turn < 30; turn++) {
                await Promise.resolve()
                if (dirty) render()
            }
        },
        finish(id, error) {
            tasks.set(id, {...tasks.get(id), status: error ? "error" : "completed"})
            const run = pending.get(id)
            pending.delete(id)
            if (error) run.reject(new Error(error))
            else run.resolve()
        },
        dispose() {slots.forEach(slot => slot?.cleanup?.())},
    }
}

export function researchTask(id, status = "idle", kind = "deepresearch") {
    return {id, kind, status, updated_at: 1, config: kind === "autoresearch" ? serverOptions.defaults : {topic: id, engine: "advanced"}}
}
