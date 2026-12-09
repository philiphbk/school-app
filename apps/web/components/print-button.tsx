"use client";

export function PrintButton({ label = "Print", secondary = true }: { label?: string; secondary?: boolean }) {
  return (
    <button type="button" className={secondary ? "secondary no-print" : "no-print"} onClick={() => window.print()}>
      {label}
    </button>
  );
}
