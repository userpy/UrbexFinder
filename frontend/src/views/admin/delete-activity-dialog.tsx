"use client";
import { useEffect, useRef, useState } from "react";
import { api } from "@/shared/api";
import { Button } from "@/shared/ui/button";

export function DeleteActivityDialog({
  id,
  onClose,
  onDeleted,
}: {
  id: number | null;
  onClose: () => void;
  onDeleted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const clearAll = id === null;

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  return (
    <dialog
      ref={dialog}
      className="route-confirm"
      aria-labelledby="delete-activity-title"
      onCancel={(event) => {
        event.preventDefault();
        event.stopPropagation();
        if (!busy) onClose();
      }}
    >
      <h2 id="delete-activity-title">
        {clearAll ? "Очистить журнал действий?" : "Удалить действие?"}
      </h2>
      <p>
        {clearAll
          ? "Все записи журнала будут удалены без возможности восстановления."
          : "Запись журнала будет удалена без возможности восстановления."}
      </p>
      <p>Операция останется в служебном аудите администратора.</p>
      {error && <p role="alert">{error}</p>}
      <div className="actions">
        <Button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api(
                clearAll ? "/admin/activity" : `/admin/activity/${id}`,
                { method: "DELETE" },
              );
              onDeleted();
            } catch (e) {
              setError((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          Да, удалить
        </Button>
        <Button
          type="button"
          autoFocus
          variant="outline"
          disabled={busy}
          onClick={onClose}
        >
          Нет
        </Button>
      </div>
    </dialog>
  );
}
