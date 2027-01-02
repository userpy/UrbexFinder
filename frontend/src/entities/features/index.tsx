"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api } from "@/shared/api";

export type Features = { renovation: boolean };
const Context = createContext<{
  features: Features | null;
  error: string;
  refresh: () => Promise<void>;
  apply: (features: Features) => void;
}>({ features: null, error: "", refresh: async () => {}, apply: () => {} });

export function FeaturesProvider({ children }: { children: ReactNode }) {
  const [features, setFeatures] = useState<Features | null>(null);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    try {
      const data = await api<Features>("/features", {
        signal: controller.signal,
      });
      if (typeof data.renovation !== "boolean")
        throw new Error("Некорректные настройки");
      if (!controller.signal.aborted) {
        setFeatures(data);
        setError("");
      }
    } catch {
      if (!controller.signal.aborted)
        setError("Не удалось загрузить настройки разделов.");
    }
  }, []);
  const apply = useCallback((value: Features) => {
    request.current?.abort();
    setFeatures(value);
    setError("");
  }, []);

  useEffect(() => {
    const initial = setTimeout(() => void refresh(), 0);
    const onFocus = () => void refresh();
    const timer = setInterval(onFocus, 60_000);
    window.addEventListener("focus", onFocus);
    return () => {
      request.current?.abort();
      clearTimeout(initial);
      clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [refresh]);

  return (
    <Context.Provider value={{ features, error, refresh, apply }}>
      {children}
    </Context.Provider>
  );
}

export const useFeatures = () => useContext(Context);
