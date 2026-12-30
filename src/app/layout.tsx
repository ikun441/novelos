import type { Metadata } from "next";
import { WorkspaceAccess } from "@/components/workspace-access";
import { appearanceInitScript } from "@/lib/appearance";
import "./globals.css";
import "./appearance.css";
import "./markdown.css";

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
            __html: appearanceInitScript,
          }}
        />
      </head>
      <body><WorkspaceAccess>{children}</WorkspaceAccess></body>
    </html>
  );
}
