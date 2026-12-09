import type { Component, Policy } from "@/lib/types";

// Client-side checks mirror the API so teachers see problems as they type.
// The API validates again and is the authority.

export type Entry = { status: "" | "entered" | "absent" | "exempt"; components: Record<string, string> };

function named(label: string): string {
  const word = label === label.toUpperCase() ? label : label.toLowerCase();
  return `${/^[aeio]/i.test(word) ? "an" : "a"} ${word}`;
}

export function componentError(component: Component, raw: string): string | null {
  const value = raw.trim();
  if (value === "") return `Enter ${named(component.label)} score or choose the applicable status.`;
  if (!/^\d+(\.\d+)?$/.test(value)) return `Enter ${named(component.label)} score from 0 to ${component.max}.`;
  const number = Number(value);
  if (number < 0 || number > component.max) return `Enter ${named(component.label)} score from 0 to ${component.max}.`;
  if (/\.\d{2,}$/.test(value)) return `${component.label} scores can have at most one decimal place.`;
  return null;
}

export function entryError(policy: Policy, entry: Entry): string | null {
  if (entry.status !== "entered") return null;
  for (const component of policy.components) {
    const error = componentError(component, entry.components[component.key] ?? "");
    if (error) return error;
  }
  return null;
}

export function liveTotal(policy: Policy, entry: Entry): { total: string; grade: string } | null {
  if (entry.status === "absent" && policy.absent_counts_as_zero) return { total: "0.0", grade: gradeFor(policy, 0) };
  if (entry.status !== "entered" || entryError(policy, entry)) return null;
  // Work in tenths to avoid floating-point drift.
  const tenths = policy.components.reduce(
    (sum, c) => sum + Math.round(Number(entry.components[c.key]) * 10),
    0,
  );
  const max = policy.components.reduce((sum, c) => sum + c.max, 0);
  const percent = Math.round((tenths * 100) / max) / 10;
  return { total: (tenths / 10).toFixed(1), grade: gradeFor(policy, percent) };
}

export function gradeFor(policy: Policy, percent: number): string {
  const bands = [...policy.bands].sort((a, b) => b.min - a.min);
  return (bands.find((b) => percent >= b.min) ?? bands[bands.length - 1]).grade;
}

export function sameEntry(a: Entry, b: Entry): boolean {
  if (a.status !== b.status) return false;
  if (a.status !== "entered") return true;
  const keys = new Set([...Object.keys(a.components), ...Object.keys(b.components)]);
  for (const key of keys) {
    const x = (a.components[key] ?? "").trim();
    const y = (b.components[key] ?? "").trim();
    if (x === y) continue;
    if (x === "" || y === "" || Number(x) !== Number(y)) return false;
  }
  return true;
}
