const dateTime = new Intl.DateTimeFormat("en-NG", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const dateOnly = new Intl.DateTimeFormat("en-NG", { day: "numeric", month: "long", year: "numeric" });
const timeOnly = new Intl.DateTimeFormat("en-NG", { hour: "numeric", minute: "2-digit" });

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? dateTime.format(new Date(iso)) : "";
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  // A plain calendar date ("2026-12-09") is that day wherever the reader is,
  // not UTC midnight shifted into the browser's time zone.
  const plain = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const date = plain ? new Date(Number(plain[1]), Number(plain[2]) - 1, Number(plain[3])) : new Date(iso);
  return dateOnly.format(date);
}

export function formatTime(iso: string | Date): string {
  return timeOnly.format(typeof iso === "string" ? new Date(iso) : iso).toLowerCase();
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  submitted: "Submitted",
  returned: "Changes requested",
  approved: "Approved",
  published: "Released",
  superseded: "Replaced by a correction",
  withdrawn: "Withdrawn",
};

export const ROLE_LABEL: Record<string, string> = {
  admin: "Administrator",
  coordinator: "Results coordinator",
  approver: "Approver",
  teacher: "Teacher",
  bursar: "Bursar",
  guardian: "Guardian",
};

export function downloadCsv(filename: string, rows: (string | number | null | undefined)[][]): void {
  const escape = (value: string | number | null | undefined) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  };
  const blob = new Blob([rows.map((r) => r.map(escape).join(",")).join("\n") + "\n"], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

/** ₦45,000.00 from integer kobo. */
export function formatNaira(kobo: number): string {
  const sign = kobo < 0 ? "−" : "";
  const abs = Math.abs(kobo);
  const naira = Math.floor(abs / 100).toLocaleString("en-NG");
  return `${sign}₦${naira}.${String(abs % 100).padStart(2, "0")}`;
}

/** Integer kobo from what someone typed ("45,000" or "45000.50"), or null if it isn't an amount. */
export function parseNaira(text: string): number | null {
  const clean = text.replace(/[₦,\s]/g, "");
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
  const [whole, part = ""] = clean.split(".");
  const kobo = Number(whole) * 100 + Number(part.padEnd(2, "0"));
  return Number.isSafeInteger(kobo) ? kobo : null;
}

export const METHOD_LABEL: Record<string, string> = {
  cash: "Cash",
  transfer: "Bank transfer",
  pos: "POS",
  cheque: "Cheque",
  paystack: "Paystack (online)",
};
