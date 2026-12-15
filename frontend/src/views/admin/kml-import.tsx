"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Upload } from "lucide-react";
import { Category, CategoryIcon } from "@/entities/place";
import { api, Page } from "@/shared/api";
import { Button } from "@/shared/ui/button";
import { IconSelect } from "@/shared/ui/icon-select";

type ImportResult = {
  imported: number;
  total: number;
  duplicates: number;
  invalid: number;
  unsupported: number;
};

export function KmlImport({ onBusyChange }: { onBusyChange: (busy: boolean) => void }) {
  const [categories, setCategories] = useState<Category[]>([]);
  const [category, setCategory] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const abort = new AbortController();
    async function loadCategories() {
      const items: Category[] = [];
      for (let page = 1; ; page++) {
        const response = await api<Page<Category>>(`/categories?page=${page}`, { signal: abort.signal });
        items.push(...response.items);
        if (items.length >= response.total || !response.items.length) break;
      }
      if (!abort.signal.aborted) setCategories(items);
    }
    loadCategories()
      .catch((e: Error) => { if (!abort.signal.aborted) setError(e.message); })
      .finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setResult(null);
    if (!file || !category) {
      setError("Выберите файл KML и категорию.");
      return;
    }
    if (!file.name.toLowerCase().endsWith(".kml")) {
      setError("Выберите файл с расширением .kml");
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setError("Размер KML не должен превышать 10 МБ");
      return;
    }
    setBusy(true);
    onBusyChange(true);
    try {
      const data = new FormData();
      data.append("file", file);
      data.append("category_id", category);
      setResult(await api<ImportResult>("/admin/places/import-kml", { method: "POST", body: data }));
      setFile(null);
      if (input.current) input.current.value = "";
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      onBusyChange(false);
    }
  }

  return (
    <form className="panel" style={{ width: "100%", maxWidth: 750, minWidth: 0 }} onSubmit={submit} aria-busy={busy}>
      <p className="muted">
        Точки из файла будут сразу опубликованы в выбранной категории.
        Названия, описания и адреса сохранятся. Линии и полигоны будут пропущены.
      </p>
      <IconSelect
        name="import_category"
        label="Категория для загружаемых мест"
        value={category}
        options={categories.map((item) => ({
          value: String(item.id), label: item.name,
          icon: <CategoryIcon category={item.name} icon={item.icon} />,
        }))}
        onChange={(value) => { setCategory(value); setResult(null); }}
        placeholder={loading ? "Загрузка категорий…" : "Выберите категорию"}
        disabled={loading || busy}
        required
      />
      {!loading && !categories.length && !error && (
        <p className="notice">Нет доступных категорий. Администратор может добавить их в разделе «Категории».</p>
      )}
      <label>
        Файл KML
        <input ref={input} type="file" accept=".kml,application/vnd.google-earth.kml+xml"
          required disabled={busy} onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setError("");
            setResult(null);
          }} />
      </label>
      <p className="muted">
        До 10 МБ и 5000 меток. Точки с одинаковым названием и координатами
        пропускаются, в том числе при повторной загрузке файла.
      </p>
      {error && <p className="notice" role="alert">{error}</p>}
      {result && (
        <div role="status">
          <p>Импорт завершён. Добавлено мест: {result.imported} из {result.total} меток.</p>
          <p className="muted">
            Пропущено: повторов — {result.duplicates}, некорректных точек — {result.invalid},
            других геометрий — {result.unsupported}.
          </p>
        </div>
      )}
      <Button type="submit" disabled={busy || loading || !file || !category}>
        <Upload size={16} /> {busy ? "Загрузка…" : "Загрузить и опубликовать"}
      </Button>
    </form>
  );
}
