export function isLocalArtifactLink(href: string): boolean {
    if (!href || href.startsWith("#") || href.startsWith("//")) return false
    return /^[a-z]:[\\/]/i.test(href) || /^file:\/\/\//i.test(href) || !/^[a-z][a-z\d+.-]*:/i.test(href)
}

function normalizePath(path: string): string {
    const normalized = path.replace(/\\/g, "/")
    const parts: string[] = []
    for (const part of normalized.split("/")) {
        if (!part || part === ".") continue
        if (part === "..") parts.pop()
        else parts.push(part)
    }
    return `${normalized.startsWith("/") ? "/" : ""}${parts.join("/")}`
}

export function resolveArtifactPath(href: string, workdir: string, sourcePath?: string): string {
    if (!isLocalArtifactLink(href)) throw new Error("不是本地交付物链接")
    let path = decodeURIComponent(href.split(/[?#]/)[0]).replace(/\\/g, "/")
    if (/[\u0000-\u001f]/.test(path)) throw new Error("文件路径无效")
    path = path.replace(/^file:\/\//i, "").replace(/^\/([a-z]:\/)/i, "$1")
    const root = normalizePath(workdir)
    if (!root || !/^(?:[a-z]:\/|\/)/i.test(root)) throw new Error("无法获取工作目录")
    const absolute = /^(?:[a-z]:\/|\/)/i.test(path)
    const base = sourcePath && !path.startsWith("research/") ? normalizePath(sourcePath).replace(/\/[^/]*$/, "") : root
    const resolved = normalizePath(absolute ? path : `${base}/${path}`)
    const comparable = /^[a-z]:/i.test(root) ? resolved.toLowerCase() : resolved
    const prefix = /^[a-z]:/i.test(root) ? root.toLowerCase() : root
    if (!comparable.startsWith(`${prefix}/`)) throw new Error("只能打开当前工作目录内的交付物")
    return resolved
}
