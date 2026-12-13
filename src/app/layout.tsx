import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "NovelOS · 让故事生长",
  description:
    "为小说创作者打造的写作工作站。与灵感相遇，和 Agent 一起让故事生长。",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN" className="dark" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html:
              "try{document.documentElement.classList.toggle('dark',localStorage.getItem('novelos-theme')!=='light')}catch{}",
          }}
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
