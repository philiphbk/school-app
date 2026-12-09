import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { serverApi } from "@/lib/server-api";
import { formatDate } from "@/lib/format";

export const metadata: Metadata = { title: "My children" };

type Child = {
  pupil: { id: string; name: string; first_name: string };
  class_group: string | null;
  latest: { term_id: string; term: string; class_group: string; published_at: string; average: string | null } | null;
  terms: { term_id: string; term: string }[];
  current_term: { id: string; name: string } | null;
  current_term_released: boolean;
};

export default async function FamilyHome({ searchParams }: { searchParams: Promise<{ all?: string }> }) {
  const { all } = await searchParams;
  const { data } = await serverApi<{ school: string; children: Child[] }>("/family/children");
  if (!data) return <div className="notice error" role="alert">Your children’s reports aren’t available right now. Try again shortly.</div>;
  const { children } = data;
  if (children.length === 1 && children[0].latest && !all) {
    redirect(`/family/children/${children[0].pupil.id}/reports/${children[0].latest.term_id}`);
  }
  return (
    <div className="stack-lg">
      <div className="page-head">
        <div>
          <h1>My children</h1>
          <p className="lede">Reports appear here once {data.school} releases them.</p>
        </div>
      </div>
      {children.length === 0 && (
        <div className="notice info">
          No children are linked to your account. Contact the school office if you expected to see a child here.
        </div>
      )}
      <ul className="card-list">
        {children.map((c) => (
          <li key={c.pupil.id} className="card">
            <div className="grow">
              <h2>{c.pupil.name}</h2>
              <p className="small muted">{c.class_group ?? ""}</p>
              {c.current_term && !c.current_term_released && (
                <p className="small">The school hasn’t released this term’s report yet.</p>
              )}
            </div>
            {c.latest ? (
              <Link className="button" href={`/family/children/${c.pupil.id}/reports/${c.latest.term_id}`}>
                {c.latest.term} report
                <span className="visually-hidden"> for {c.pupil.first_name}, released {formatDate(c.latest.published_at)}</span>
              </Link>
            ) : (
              <span className="muted">No reports released yet</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
