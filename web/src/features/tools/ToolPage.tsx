import { useId } from "react"
import type { ReactNode } from "react"
import "./ToolsPage.css"

export function ToolPage({ title, description, toolbar, fullHeight = false, children }: {
  title: string
  description: string
  toolbar?: ReactNode
  fullHeight?: boolean
  children: ReactNode
}) {
  const titleId = useId()
  return (
    <main className="tool-page" aria-labelledby={titleId}>
      <header className="tool-page-header">
        <div className="tool-page-heading">
          <h1 id={titleId}>{title}</h1>
          <p>{description}</p>
        </div>
        {toolbar ? <div className="tool-page-toolbar">{toolbar}</div> : null}
      </header>
      <div className={fullHeight ? "tool-page-body is-full" : "tool-page-body is-padded"}>{children}</div>
    </main>
  )
}
