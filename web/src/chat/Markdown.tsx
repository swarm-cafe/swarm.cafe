import { memo } from 'react'
import ReactMarkdown, { type ExtraProps } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import './Markdown.css'
import { clickable, withOurs, type Names } from './text'

interface Props {
  text: string
  /** the one whose tickets are meant. Null: in #help there are none */
  project: string | null
  names: Names
}

/** The text of a message. Employees write it, so it can't be trusted: HTML stays a text, and no picture is loaded. */
export const Markdown = memo(function Markdown({ text, project, names }: Props) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[[remarkGfm, { singleTilde: false }], [withOurs, { names, project }]]}
        remarkRehypeOptions={{ footnoteBackContent: () => [] }} // it would lead nowhere, as every address within a page
        urlTransform={clickable}
        components={{
          a: ({ node, href, children, ...rest }) => {
            const to = node?.properties['data-to']
            if (typeof to === 'string') return <a className={rest.className} href={to}>{children}</a>
            if (!href) return <span>{children}</span>
            const own = URL.canParse(href) && new URL(href).origin === location.origin
            return own ? <a href={href}>{children}</a> : <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
          },
          table: ({ children }) => <div className="scrolls"><table>{children}</table></div>,
          th: ({ node, children }) => <th className={side(node)}>{children}</th>,
          td: ({ node, children }) => <td className={side(node)}>{children}</td>,
          img: ({ alt }) => <span className="picture">[image: {alt}]</span>,
        }}
      >{text}</ReactMarkdown>
    </div>
  )
}, (before, now) => before.text === now.text && before.project === now.project && same(before.names, now.names))

/** Where the text of a cell stands. As a style it would be forbidden. */
const side = (node: ExtraProps['node']) => typeof node?.properties.align === 'string' ? node.properties.align : undefined

// the whole page comes again with every change, and reading the text again takes long
const same = (one: Names, other: Names) => one === other || JSON.stringify(one) === JSON.stringify(other)
