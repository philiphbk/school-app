/** Downloads the official PDF, drawn by the API from the frozen report. */
export function PdfLink({ href, label = "Download PDF" }: { href: string; label?: string }) {
  return (
    <a className="button no-print" href={href} download>
      {label}
    </a>
  );
}
