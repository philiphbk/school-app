export type Role = "admin" | "coordinator" | "approver" | "teacher" | "bursar" | "guardian";

export type Me = {
  user: { id: string; email: string; full_name: string };
  school: { id: string; name: string; slug: string; logo_version: string | null };
  roles: Role[];
};

export type TermInfo = {
  id: string;
  name: string;
  number: number;
  is_current: boolean;
  academic_year_id: string;
  academic_year: string;
  label: string;
  starts_on?: string | null;
  ends_on?: string | null;
  next_term_begins?: string | null;
};

export type PupilSummary = {
  id: string;
  admission_number: string;
  first_name: string;
  last_name: string;
  other_names: string | null;
  name: string;
  status: string;
};

export type Component = { key: string; label: string; max: number };
export type Band = { grade: string; min: number; remark: string };

export type Policy = {
  version: number;
  components: Component[];
  bands: Band[];
  absent_counts_as_zero: boolean;
  pass_mark: number;
};

export type ScoreStatus = "entered" | "absent" | "exempt";

export type MarksheetSummary = {
  id: string;
  term: TermInfo;
  class_group: { id: string; name: string };
  subject: { id: string; name: string };
  status: "draft" | "submitted" | "returned" | "approved";
  version: number;
  return_reason: string | null;
  submitted_at: string | null;
  updated_at: string | null;
  progress: { pupils: number; completed: number; missing: number };
  can_edit: boolean;
};

export type MarksheetDetail = MarksheetSummary & {
  updated_by: string | null;
  policy: Policy & { max_total: string; id: string };
  rows: {
    pupil: PupilSummary;
    status: ScoreStatus | null;
    components: Record<string, string>;
    total: string | null;
    grade: string | null;
  }[];
};

export type SubjectLine = {
  subject_id: string;
  subject: string;
  status: ScoreStatus | "missing";
  components: Record<string, string>;
  total: string | null;
  grade: string | null;
  remark: string | null;
  position: string | null;
  class_average: string | null;
  highest: string | null;
  lowest: string | null;
};

export type ReportSummary = {
  subjects_counted: number;
  total: string | null;
  max_total: string | null;
  average: string | null;
  grade: string | null;
  remark: string | null;
  position: string | null;
  cohort_size: number;
  class_average: string | null;
};

export type Report = {
  template_version: string;
  school: {
    name: string;
    tagline?: string | null;
    address?: string | null;
    phone?: string | null;
    email?: string | null;
    motto?: string | null;
    has_logo?: boolean;
  };
  term: { id: string; name: string; number: number; academic_year: string; next_term_begins?: string | null };
  attendance?: { days_open: number; days_present: number; days_absent: number } | null;
  class_group: { id: string; name: string };
  pupil: { id: string; admission_number: string; name: string };
  policy: Policy;
  subjects: SubjectLine[];
  summary: ReportSummary;
  cumulative: {
    term_names: string[];
    subjects: { subject_id: string; subject: string; terms: (string | null)[]; average: string | null }[];
    overall: { average: string; grade: string } | null;
  } | null;
  comments: { class_teacher: string | null; head: string | null };
};

export type Release = {
  id: string;
  revision: number;
  status: "approved" | "published" | "superseded" | "withdrawn";
  report_count: number;
  approved_by: string | null;
  approved_at: string;
  published_by: string | null;
  published_at: string | null;
  correction_reason: string | null;
  supersedes_id: string | null;
  template_version: string;
};

export type Delivery = {
  status: "pending" | "sent" | "failed" | "cancelled";
  attempts: number;
  sent_at: string | null;
  next_attempt_at: string | null;
  last_error: string | null;
};

export type InvitationResult = { id: string; token: string; expires_at: string; emailed: boolean; email: string };

export type InvoiceInfo = {
  id: string;
  number: string;
  title: string;
  term: string | null;
  term_id: string;
  total_kobo: number;
  paid_kobo: number;
  balance_kobo: number;
  due_on: string | null;
  created_at: string;
  voided: boolean;
  void_reason: string | null;
  lines: { description: string; amount_kobo: number }[];
};

export type PaymentInfo = {
  id: string;
  receipt_number: string;
  amount_kobo: number;
  method: string;
  reference: string | null;
  received_on: string;
  recorded_at: string;
  recorded_by?: string;
  note: string | null;
  is_reversal: boolean;
  reversed: boolean;
  allocations: { invoice_number: string | null; amount_kobo: number }[];
};

export type FeeAccount = {
  invoices: InvoiceInfo[];
  payments: PaymentInfo[];
  balance_kobo: number;
  credit_kobo: number;
};
