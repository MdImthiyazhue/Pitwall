import { useCallback, useEffect, useState } from "react";
import type { Conversation } from "./types";

const STORAGE = "pitwall.conversations.v1";
const MAX = 12;

function read(): Conversation[] {
  try {
    return JSON.parse(localStorage.getItem(STORAGE) || "[]");
  } catch {
    return [];
  }
}

function write(list: Conversation[]) {
  // Charts are large; if storage fills up, keep fewer conversations rather than failing.
  let keep = list.slice(0, MAX);
  while (keep.length) {
    try {
      localStorage.setItem(STORAGE, JSON.stringify(keep));
      return;
    } catch {
      keep = keep.slice(0, -1);
    }
  }
  localStorage.removeItem(STORAGE);
}

export const newId = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);

export function useConversations() {
  const [list, setList] = useState<Conversation[]>(read);
  useEffect(() => {
    const h = (e: StorageEvent) => e.key === STORAGE && setList(read());
    window.addEventListener("storage", h);
    return () => window.removeEventListener("storage", h);
  }, []);
  const save = useCallback((c: Conversation) => {
    setList((prev) => {
      const next = [c, ...prev.filter((x) => x.id !== c.id)].sort((a, b) => b.updated - a.updated);
      write(next);
      return next;
    });
  }, []);
  const remove = useCallback((id: string) => {
    setList((prev) => {
      const next = prev.filter((x) => x.id !== id);
      write(next);
      return next;
    });
  }, []);
  return { list, save, remove };
}
