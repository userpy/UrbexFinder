"use client";

import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

type Option = { value: string; label: string; icon: ReactNode };

export function IconSelect({
  name,
  label,
  value,
  options,
  onChange,
  placeholder = "Выберите значение",
  placeholderIcon,
  disabled = false,
  required = false,
}: {
  name: string;
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  placeholder?: string;
  placeholderIcon?: ReactNode;
  disabled?: boolean;
  required?: boolean;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<{
    top?: number;
    bottom?: number;
    left: number;
    width: number;
    maxHeight: number;
  } | null>(null);
  const selected = options.findIndex((option) => option.value === value);
  const current = options[selected];
  const visible = open && !disabled && options.length > 0;

  useLayoutEffect(() => {
    if (!visible) return;
    const updatePosition = () => {
      const rect = trigger.current?.getBoundingClientRect();
      if (!rect) return;
      const below = window.innerHeight - rect.bottom - 12;
      const above = rect.top - 12;
      const opensUp =
        below < Math.min(menu.current?.scrollHeight ?? 320, 320) &&
        above > below;
      const width = Math.min(rect.width, window.innerWidth - 16);
      setPosition({
        ...(opensUp
          ? { bottom: window.innerHeight - rect.top + 4 }
          : { top: rect.bottom + 4 }),
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        width,
        maxHeight: Math.max(0, Math.min(320, opensUp ? above : below)),
      });
    };
    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [visible, options.length]);

  useEffect(() => {
    if (!visible) return;
    items.current[Math.max(0, selected)]?.focus({ preventScroll: true });
    items.current[Math.max(0, selected)]?.scrollIntoView({ block: "nearest" });
    const dismiss = (event: PointerEvent) => {
      const target = event.target;
      if (
        target instanceof Node &&
        !root.current?.contains(target) &&
        !menu.current?.contains(target)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [visible, selected]);

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  return (
    <div
      ref={root}
      className="icon-select-field"
      onBlur={(event) => {
        const target = event.relatedTarget;
        if (
          !(target instanceof Node) ||
          (!event.currentTarget.contains(target) &&
            !menu.current?.contains(target))
        )
          setOpen(false);
      }}
      onKeyDown={(event) => {
        if (visible && event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          close();
        } else if (visible && event.key === "Tab") close();
      }}
    >
      <label id={`${id}-label`} htmlFor={`${id}-trigger`}>
        {label}
      </label>
      <input type="hidden" name={name} value={value} disabled={disabled} />
      <button
        ref={trigger}
        id={`${id}-trigger`}
        type="button"
        className="icon-select-trigger"
        disabled={disabled}
        aria-labelledby={`${id}-label ${id}-value`}
        aria-haspopup="listbox"
        aria-expanded={visible}
        aria-controls={visible ? `${id}-options` : undefined}
        onClick={() => setOpen(!open)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setOpen(true);
          }
        }}
      >
        <span className="icon-select-icon" aria-hidden="true">
          {current?.icon ?? placeholderIcon}
        </span>
        <span
          id={`${id}-value`}
          className={current ? "icon-select-value" : "icon-select-value muted"}
        >
          {current?.label ?? placeholder}
        </span>
        <ChevronDown
          className="icon-select-chevron"
          size={16}
          aria-hidden="true"
        />
      </button>
      {visible &&
        createPortal(
          <div
            ref={menu}
            id={`${id}-options`}
            role="listbox"
            aria-labelledby={`${id}-label`}
            aria-required={required}
            className="icon-select-options"
            style={position ?? undefined}
          >
            {options.map((option, index) => (
              <button
                key={option.value}
                type="button"
                role="option"
                aria-selected={value === option.value}
                tabIndex={-1}
                ref={(element) => {
                  items.current[index] = element;
                }}
                onClick={() => {
                  onChange(option.value);
                  close();
                }}
                onKeyDown={(event) => {
                  let next =
                    event.key === "Home"
                      ? 0
                      : event.key === "End"
                        ? options.length - 1
                        : event.key === "ArrowDown"
                          ? (index + 1) % options.length
                          : event.key === "ArrowUp"
                            ? (index + options.length - 1) % options.length
                            : -1;
                  if (
                    event.key.length === 1 &&
                    event.key !== " " &&
                    !event.ctrlKey &&
                    !event.metaKey &&
                    !event.altKey
                  ) {
                    const match = options.findIndex((_, offset) =>
                      options[(index + offset + 1) % options.length].label
                        .toLocaleLowerCase("ru")
                        .startsWith(event.key.toLocaleLowerCase("ru")),
                    );
                    if (match >= 0) next = (index + match + 1) % options.length;
                  }
                  if (next >= 0) {
                    event.preventDefault();
                    items.current[next]?.focus({ preventScroll: true });
                    items.current[next]?.scrollIntoView({ block: "nearest" });
                  }
                }}
              >
                <span className="icon-select-icon" aria-hidden="true">
                  {option.icon}
                </span>
                <span className="icon-select-value">{option.label}</span>
                {value === option.value && (
                  <Check size={16} aria-hidden="true" />
                )}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </div>
  );
}
