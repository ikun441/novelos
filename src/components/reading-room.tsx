"use client";

import { type ReactNode, useEffect, useState } from "react";

type Book = { id: string; title: string; chapters: { id: string; title: string }[] };
type Chapter = { title: string; content: string };
type Selection = { novel_id: string; chapter_id: string };

export function ReadingRoom({ children, onExpired }: { children: ReactNode; onExpired: () => void }) {
  const [books, setBooks] = useState<Book[] | null>(null);
  const [selected, setSelected] = useState<Selection | null>(null);
  const [chapter, setChapter] = useState<Chapter | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const path = selected ? "chapter?" + new URLSearchParams(selected) : "library";
    async function read() {
      try {
        const response = await fetch("/api/auth/" + path, {
          cache: "no-store", credentials: "same-origin", signal: controller.signal,
        });
        if (response.status === 401 || response.status === 403) {
          onExpired();
          return;
        }
        if (!response.ok) throw new Error();
        const result = await response.json();
        if (controller.signal.aborted) return;
        if (selected) setChapter(result);
        else setBooks(result);
      } catch {
        if (!controller.signal.aborted) setError("暂时无法读取作品，请刷新书架。");
      }
    }
    void read();
    return () => controller.abort();
  }, [selected, revision, onExpired]);

  function select(next: Selection | null) {
    setError("");
    setChapter(null);
    setSelected(next);
    if (!next) {
      setBooks(null);
      setRevision(value => value + 1);
    }
  }
  return (
    <div className="reading-room">
      <header>{children}</header>
      <main>
        <nav aria-label="授权作品与章节">
          <div><strong>作品目录</strong><button onClick={() => select(null)}>刷新书架</button></div>
          {books?.map(book => (
            <section key={book.id}>
              <h2>{book.title}</h2>
              {book.chapters.length === 0 && <p>暂无章节</p>}
              {book.chapters.map(item => (
                <button key={item.id} aria-current={selected?.chapter_id === item.id && selected.novel_id === book.id}
                  onClick={() => select({ novel_id: book.id, chapter_id: item.id })}>
                  {item.title}
                </button>
              ))}
            </section>
          ))}
        </nav>
        <article key={selected?.chapter_id} aria-live="polite">
          {error ? <p role="alert">{error}</p> : chapter ? (
            <><h1>{chapter.title}</h1><div>{chapter.content || "本章暂无正文。"}</div></>
          ) : <p>{!books || selected ? "正在读取…" : books.length
            ? "从左侧目录选择章节，开始阅读。" : "还没有可阅读的作品。请联系本机管理员授权。"}</p>}
        </article>
      </main>
    </div>
  );
}
