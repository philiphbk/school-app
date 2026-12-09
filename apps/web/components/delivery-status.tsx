import { formatDateTime } from "@/lib/format";
import type { Delivery } from "@/lib/types";

/** One line on whether an email reached the provider. */
export function DeliveryStatus({ delivery }: { delivery: Delivery | null | undefined }) {
  if (!delivery) return null;
  switch (delivery.status) {
    case "sent":
      return <span className="small muted">Email sent {formatDateTime(delivery.sent_at)}</span>;
    case "pending":
      return (
        <span className="small muted">
          {delivery.attempts === 0
            ? "Email queued"
            : `Email not sent yet, trying again ${formatDateTime(delivery.next_attempt_at)}`}
        </span>
      );
    case "failed":
      return (
        <span className="small error-text" title={delivery.last_error ?? undefined}>
          Email failed. Send a new link or copy it by hand.
        </span>
      );
    default:
      return null;
  }
}
