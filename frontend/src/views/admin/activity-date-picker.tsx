"use client";

import { useEffect, useId, useRef, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, X } from "lucide-react";
import { Button } from "@/shared/ui/button";

function dateValue(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function CalendarDialog({ value, onChange, onClose }: {
  value: string;
  onChange: (value: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [month, setMonth] = useState(() => {
    const date = value ? new Date(`${value}T12:00:00`) : new Date();
    return new Date(date.getFullYear(), date.getMonth(), 1, 12);
  });
  const today = dateValue(new Date());
  const offset = (month.getDay() + 6) % 7;
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();

  useEffect(() => {
    dialog.current?.showModal();
    const selected = dialog.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    const current = dialog.current?.querySelector<HTMLButtonElement>('[aria-current="date"]');
    (selected ?? current)?.focus();
  }, []);

  function close() {
    dialog.current?.close();
    onClose();
  }

  function shiftMonth(step: number) {
    setMonth(new Date(month.getFullYear(), month.getMonth() + step, 1, 12));
  }

  return (
    <dialog ref={dialog} className="activity-calendar" aria-label="Дата журнала"
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="activity-calendar-heading">
        <h2>Выберите дату</h2>
        <Button type="button" variant="ghost" aria-label="Закрыть календарь" onClick={close}>
          <X size={18} aria-hidden="true" />
        </Button>
      </div>
      <div className="activity-calendar-month">
        <Button type="button" variant="ghost" aria-label="Предыдущий месяц" onClick={() => shiftMonth(-1)}>
          <ChevronLeft size={18} aria-hidden="true" />
        </Button>
        <strong id={titleId} aria-live="polite">{month.toLocaleDateString("ru-RU", { month: "long", year: "numeric" })}</strong>
        <Button type="button" variant="ghost" aria-label="Следующий месяц" onClick={() => shiftMonth(1)}>
          <ChevronRight size={18} aria-hidden="true" />
        </Button>
      </div>
      <div className="activity-calendar-days" role="group" aria-labelledby={titleId}>
        {["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"].map((day) => <span key={day} aria-hidden="true">{day}</span>)}
        {Array.from({ length: offset }, (_, i) => <span key={`empty-${i}`} aria-hidden="true" />)}
        {Array.from({ length: days }, (_, i) => {
          const date = new Date(month.getFullYear(), month.getMonth(), i + 1, 12);
          const day = dateValue(date);
          return <button key={day} type="button" aria-pressed={day === value}
            aria-current={day === today ? "date" : undefined}
            aria-label={date.toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" })}
            onClick={() => { onChange(day); close(); }}>{i + 1}</button>;
        })}
      </div>
    </dialog>
  );
}

export function ActivityDatePicker({ value, onChange }: {
  value: string;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="activity-date-picker">
      <Button type="button" variant="outline" aria-haspopup="dialog" aria-expanded={open}
        aria-label={`Открыть календарь: ${value ? new Date(`${value}T12:00:00`).toLocaleDateString("ru-RU") : "все даты"}`}
        onClick={() => setOpen(true)}>
        <CalendarDays size={18} aria-hidden="true" />
        {value ? new Date(`${value}T12:00:00`).toLocaleDateString("ru-RU") : "Выбрать дату"}
      </Button>
      {open && <CalendarDialog value={value} onChange={onChange} onClose={() => setOpen(false)} />}
    </div>
  );
}
