import { clsx } from "clsx";

// cn("card", isOpen && "card-open") -> "card card-open", or just "card" when isOpen is false
export function cn(...classes) {
  return clsx(classes);
}

export function formatValue(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "number" && !Number.isInteger(value)) return value.toLocaleString("en", { maximumFractionDigits: 2 });
  return String(value);
}

// 1843.2 -> "1.84 s", 12.4 -> "12 ms"
export function formatMs(ms) {
  if (ms === null || ms === undefined) return "";
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return ms < 1 ? "<1 ms" : `${Math.round(ms)} ms`;
}
