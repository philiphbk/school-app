"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import type { TermInfo } from "@/lib/types";

/** Choose a term; the current term is selected by default. */
export function TermPicker({ value, onChange }: { value: string | null; onChange: (termId: string) => void }) {
  const [terms, setTerms] = useState<TermInfo[]>([]);
  useEffect(() => {
    api<TermInfo[]>("/terms").then((list) => {
      setTerms(list);
      if (!value) {
        const current = list.find((t) => t.is_current) ?? list[0];
        if (current) onChange(current.id);
      }
    }).catch(() => setTerms([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (terms.length === 0) return null;
  return (
    <div className="field" style={{ minWidth: "14rem" }}>
      <label htmlFor="term-picker">Term</label>
      <select id="term-picker" value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
        {terms.map((t) => (
          <option key={t.id} value={t.id}>
            {t.label}{t.is_current ? " (current)" : ""}
          </option>
        ))}
      </select>
    </div>
  );
}
