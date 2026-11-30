import {Fragment, useEffect, useLayoutEffect, useRef, useState} from "react"
import type {KeyboardEvent, MouseEvent} from "react"
import {createPortal} from "react-dom"
import {taskProperties, taskTitle} from "./history.ts"
import type {HistoryTask} from "./history.ts"
import "./TaskHistoryActions.css"

export function useTaskHistoryActions(tasks: HistoryTask[], isTaskRunning: (id: string) => boolean, remove: (id: string) => Promise<boolean>) {
    const [menu, setMenu] = useState<{id: string; x: number; y: number} | null>(null)
    const [panel, setPanel] = useState<{id: string; mode: "properties" | "delete"} | null>(null)
    const [deleting, setDeleting] = useState(false)
    const [error, setError] = useState("")
    const menuRef = useRef<HTMLDivElement>(null)
    const dialogRef = useRef<HTMLDialogElement>(null)
    const triggerRef = useRef<HTMLElement | null>(null)
    const fallbackRef = useRef<HTMLElement | null>(null)
    const deleteLock = useRef(false)
    const menuTask = tasks.find(task => task.id === menu?.id)
    const panelTask = tasks.find(task => task.id === panel?.id)

    function close(deleted = false) {
        dialogRef.current?.close()
        setMenu(null)
        setPanel(null)
        const target = !deleted && triggerRef.current?.isConnected ? triggerRef.current : fallbackRef.current
        target?.focus()
    }

    useLayoutEffect(() => {
        const element = menuRef.current
        if (!menu || !element) return
        const rect = element.getBoundingClientRect()
        element.style.left = `${Math.max(8, Math.min(menu.x, window.innerWidth - rect.width - 8))}px`
        element.style.top = `${Math.max(8, Math.min(menu.y, window.innerHeight - rect.height - 8))}px`
        element.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({preventScroll: true})
    }, [menu])

    useEffect(() => {
        if (!menu) return
        const outside = (event: PointerEvent) => {
            if (!menuRef.current?.contains(event.target as Node)) setMenu(null)
        }
        const dismiss = () => setMenu(null)
        window.addEventListener("pointerdown", outside)
        window.addEventListener("scroll", dismiss, true)
        window.addEventListener("resize", dismiss)
        return () => {
            window.removeEventListener("pointerdown", outside)
            window.removeEventListener("scroll", dismiss, true)
            window.removeEventListener("resize", dismiss)
        }
    }, [menu])

    useEffect(() => {
        const dialog = dialogRef.current
        if (panelTask && dialog && !dialog.open) dialog.showModal()
    }, [panel, panelTask])

    function open(event: MouseEvent<HTMLButtonElement> | KeyboardEvent<HTMLButtonElement>, id: string) {
        event.preventDefault()
        triggerRef.current = event.currentTarget
        fallbackRef.current = event.currentTarget.closest("aside")?.querySelector<HTMLButtonElement>("button") ?? null
        const rect = event.currentTarget.getBoundingClientRect()
        const mouse = "clientX" in event && (event.clientX !== 0 || event.clientY !== 0)
        setMenu({id, x: mouse ? event.clientX : rect.left + 16, y: mouse ? event.clientY : rect.bottom})
    }

    function showPanel(mode: "properties" | "delete") {
        if (!menuTask) return
        setPanel({id: menuTask.id, mode})
        setError("")
        setMenu(null)
    }

    async function confirmDelete() {
        if (!panelTask || isTaskRunning(panelTask.id) || panelTask.status === "running" || deleteLock.current) return
        deleteLock.current = true
        setDeleting(true)
        setError("")
        try {
            if (await remove(panelTask.id)) close(true)
            else setError("删除未成功，请检查任务状态后重试。")
        } catch (reason) {
            setError(String(reason))
        } finally {
            deleteLock.current = false
            setDeleting(false)
        }
    }

    function menuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
        const buttons = Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])
        if (event.key === "Escape") {
            event.preventDefault()
            close()
        } else if (event.key === "Tab") {
            setMenu(null)
        } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
            event.preventDefault()
            const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
            const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (current + (event.key === "ArrowUp" ? -1 : 1) + buttons.length) % buttons.length
            buttons[next]?.focus()
        }
    }

    return {
        historyProps: (id: string) => ({
            "aria-haspopup": "menu" as const,
            onContextMenu: (event: MouseEvent<HTMLButtonElement>) => open(event, id),
            onKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => {
                if (event.key === "ContextMenu" || event.key === "F10" && event.shiftKey) open(event, id)
            },
        }),
        historyDialogs: typeof document === "undefined" ? null : createPortal(<>
            {menu && menuTask && <div className="session-menu task-history-menu" role="menu" aria-label="实例操作" ref={menuRef}
                style={{left: menu.x, top: menu.y}} onKeyDown={menuKeyDown}>
                <button type="button" role="menuitem" onClick={() => showPanel("properties")}>查看属性</button>
                <button type="button" role="menuitem" className="task-history-danger" disabled={isTaskRunning(menuTask.id) || menuTask.status === "running"}
                    title={isTaskRunning(menuTask.id) || menuTask.status === "running" ? "请等待运行结束后删除" : undefined} onClick={() => showPanel("delete")}>删除</button>
            </div>}
            {panel && panelTask && <dialog ref={dialogRef} className="task-history-dialog" aria-labelledby="task-history-heading"
                onCancel={event => {event.preventDefault(); if (!deleting) close()}}
                onClick={event => {if (event.target === event.currentTarget && !deleting) close()}}>
                <div className="task-history-dialog-body">
                    <h2 id="task-history-heading">{panel.mode === "properties" ? "实例属性" : "删除实例"}</h2>
                    {panel.mode === "properties" ? <dl>{taskProperties(panelTask).map(([label, value]) =>
                        <Fragment key={label}><dt>{label}</dt><dd>{value}</dd></Fragment>)}</dl> : <>
                        <p>确定删除「{taskTitle(panelTask)}」吗？</p>
                        <p className="task-history-note">删除后无法恢复该实例的历史记录。</p>
                        {isTaskRunning(panelTask.id) && <p role="status">请等待运行结束后删除。</p>}
                        {error && <p role="alert">{error}</p>}
                    </>}
                    <div className="task-history-dialog-actions">
                        <button type="button" className="props-close" disabled={deleting} onClick={() => close()} autoFocus>{panel.mode === "properties" ? "关闭" : "取消"}</button>
                        {panel.mode === "delete" && <button type="button" className="props-close task-history-confirm" disabled={isTaskRunning(panelTask.id) || panelTask.status === "running" || deleting}
                            onClick={() => void confirmDelete()}>{deleting ? "正在删除…" : "确认删除"}</button>}
                    </div>
                </div>
            </dialog>}
        </>, document.body),
    }
}
