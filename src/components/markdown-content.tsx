"use client";

import { memo } from "react";
import Image from "next/image";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";

const plugins = [remarkGfm];

// Keep arbitrary HTML inert and share the same URL policy across every reader.
export function markdownUrl(value: string) {
  const url = defaultUrlTransform(value);
  return /^(?:https?:|mailto:)/i.test(url) || !url.includes(":") ? url : "";
}

function isImageSource(src: unknown): src is string {
  if (typeof src !== "string" || !src || src.trim() !== src) return false;
  try {
    new URL(src, "https://example.invalid/");
    return true;
  } catch {
    return false;
  }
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
          img: ({ src, alt, title }) => interactive && isImageSource(src) ? (
            <Image src={src} alt={alt || ""} title={title} unoptimized width={0} height={0}
              style={{ width: "auto", height: "auto" }} loading="lazy" decoding="async" referrerPolicy="no-referrer" />
          ) : <span className="markdown-image-label">{alt || "图片"}</span>,
          table: ({ children }) => <div className="markdown-table-scroll"><table>{children}</table></div>,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
});
