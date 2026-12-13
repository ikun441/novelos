"use client";

import { memo } from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

const plugins = [remarkGfm];

// Keep arbitrary HTML inert and share the same URL policy across every reader.
export function markdownUrl(value: string) {
  const url = defaultUrlTransform(value);
  return /^(?:https?:|mailto:)/i.test(url) || !url.includes(":") ? url : "";
}

export const MarkdownContent = memo(function MarkdownContent({
  content,
  className = "",
  compact = false,
  interactive = true,
}: {
  content: string;
  className?: string;
  compact?: boolean;
  interactive?: boolean;
}) {
  return (
    <div className={`markdown-content ${compact ? "markdown-compact" : ""} ${className}`}>
      <ReactMarkdown
        remarkPlugins={plugins}
        skipHtml
        urlTransform={markdownUrl}
        components={{
          a: ({ href, children, title }) => interactive && href ? (
            <a href={href} title={title} target={/^https?:/i.test(href) ? "_blank" : undefined} rel="noopener noreferrer">{children}</a>
          ) : <span>{children}</span>,
          img: ({ src, alt, title }) => interactive && src ? (
            // Markdown images are source content; loading is deferred until visible.
            // eslint-disable-next-line @next/next/no-img-element
            <img src={src} alt={alt || ""} title={title} loading="lazy" decoding="async" referrerPolicy="no-referrer" />
          ) : <span className="markdown-image-label">{alt || "图片"}</span>,
          table: ({ children }) => <div className="markdown-table-scroll"><table>{children}</table></div>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
