import { useEffect, useRef, useState } from "react";
import { cx } from "./ui";

export function MultiSelect({ label, options, value, onChange }: {
  label: string;
  options: { value: string; count?: number }[];
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  const summary = value.length === 0 ? "All" : value.length <= 2 ? value.join(", ") : `${value.length} selected`;
  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Filter ${label}`}
        onClick={() => setOpen((o) => !o)}
        className={cx(
          "flex max-w-[220px] items-center gap-1 rounded-md border px-2.5 py-1.5 text-sm",
          value.length ? "border-navy bg-info-bg text-ink" : "border-line bg-white text-ink2",
        )}
      >
        <span className="font-medium">{label}:</span>
        <span className="truncate">{summary}</span>
        <span className="text-muted">▾</span>
      </button>
      {open && (
        <div role="listbox" aria-multiselectable className="absolute z-20 mt-1 max-h-72 w-64 overflow-y-auto rounded-md border border-line bg-white p-1 shadow-lg">
          <button type="button" className="w-full rounded px-2 py-1 text-left text-xs text-ink2 hover:bg-plane" onClick={() => onChange([])}>
            Clear ({label}: all)
          </button>
          {options.map((o) => {
            const checked = value.includes(o.value);
            return (
              <label key={o.value} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm hover:bg-plane">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => onChange(checked ? value.filter((v) => v !== o.value) : [...value, o.value])}
                />
                <span className="flex-1 truncate">{o.value}</span>
                {o.count != null && <span className="text-xs tabular-nums text-muted">{o.count.toLocaleString()}</span>}
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}
