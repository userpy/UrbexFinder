"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileArchive, FileCode, FileSpreadsheet, Upload } from "lucide-react";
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
  categories?: number;
};

type ImportFormat = "kml" | "kmz" | "csv";
const formats: Record<ImportFormat, string> = {
  kml: ".kml,application/vnd.google-earth.kml+xml",
  kmz: ".kmz,application/vnd.google-earth.kmz",
  csv: ".csv,text/csv",
};

export function CatalogImport({ onBusyChange }: { onBusyChange: (busy: boolean) => void }) {
  const [format, setFormat] = useState<ImportFormat>("kml");
  const needsCategory = format === "kml";
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoryRevision, setCategoryRevision] = useState(0);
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
  }, [categoryRevision]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setResult(null);
    if (!file || (needsCategory && !category)) {
      setError(needsCategory ? "Выберите файл KML и категорию." : "Выберите файл для импорта.");
      return;
    }
    if (!file.name.toLowerCase().endsWith(`.${format}`)) {
      setError(`Выберите файл с расширением .${format}`);
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setError("Размер файла не должен превышать 10 МБ");
      return;
    }
    setBusy(true);
    onBusyChange(true);
    try {
      const data = new FormData();
      data.append("file", file);
      if (needsCategory) data.append("category_id", category);
      setResult(await api<ImportResult>(`/admin/places/import-${format}`, { method: "POST", body: data }));
      setFile(null);
      if (input.current) input.current.value = "";
      if (!needsCategory) {
        setLoading(true);
        setCategoryRevision((value) => value + 1);
      }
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
        Места из файла будут сразу опубликованы. Названия, описания и адреса сохранятся.
      </p>
      <IconSelect
        name="import_format"
        label="Формат файла"
        value={format}
        disabled={busy}
        options={[
          { value: "kml", label: "KML — выбрать категорию", icon: <FileCode size={18} /> },
          { value: "kmz", label: "KMZ — категории из папок", icon: <FileArchive size={18} /> },
          { value: "csv", label: "CSV — категории из файла", icon: <FileSpreadsheet size={18} /> },
        ]}
        onChange={(value) => {
          setFormat(value as ImportFormat);
          setFile(null);
          setError("");
          setResult(null);
          if (input.current) input.current.value = "";
        }}
      />
      {needsCategory ? <IconSelect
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
      /> : (
        <p className="muted">
          {format === "kmz"
            ? "Категории берутся из названий папок KMZ. Для вложенных папок используется ближайшая категория."
            : "CSV в UTF-8: обязательные столбцы name, latitude, longitude (или lat, lon). Категория берётся из столбца category. Разделитель — запятая или точка с запятой."}
          {" "}Новые категории создаются автоматически. Если категория не указана, используется «Другое».
        </p>
      )}
      {needsCategory && !loading && !categories.length && !error && (
        <p className="notice">Нет доступных категорий. Администратор может добавить их в разделе «Категории».</p>
      )}
      <div className="kml-file-field">
        <label htmlFor="catalog-import-file">Файл {format.toUpperCase()}</label>
        <input id="catalog-import-file" ref={input} type="file" hidden accept={formats[format]}
          disabled={busy} onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setError("");
            setResult(null);
          }} />
        <div className="kml-file-picker">
          <Button type="button" variant="outline" className="kml-file-button"
            disabled={busy} onClick={() => input.current?.click()} aria-describedby="kml-file-name">
            <Upload size={16} aria-hidden="true" />
            Выбрать файл
          </Button>
          <span id="kml-file-name" className="kml-file-name muted" aria-live="polite">
            {file?.name ?? "Файл не выбран"}
          </span>
        </div>
      </div>
      <p className="muted">
        До 10 МБ и 5000 мест{format === "kmz" ? "; KML внутри архива — до 10 МБ" : ""}. Места с одинаковым названием и координатами
        пропускаются, в том числе при повторной загрузке файла.
        {format !== "csv" && " Линии и полигоны будут пропущены."}
      </p>
      {error && <p className="notice" role="alert">{error}</p>}
      {result && (
        <div role="status">
          <p>Импорт завершён. Добавлено мест: {result.imported} из {result.total}.</p>
          {result.categories !== undefined && <p>Категорий в файле: {result.categories}.</p>}
          <p className="muted">
            Пропущено: повторов — {result.duplicates}, некорректных точек — {result.invalid},
            других геометрий — {result.unsupported}.
          </p>
        </div>
      )}
      <Button type="submit" disabled={busy || !file || (needsCategory && (loading || !category))}>
        <Upload size={16} /> {busy ? "Загрузка…" : "Загрузить и опубликовать"}
      </Button>
    </form>
  );
}
