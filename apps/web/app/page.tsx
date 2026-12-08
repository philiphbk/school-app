import { ReadinessStatus } from "./readiness-status";

export default function Home() {
  return (
    <>
      <header>
        <div className="container brand">
          <span className="brand-mark" aria-hidden="true">G</span>
          <span>GISL Schools</span>
        </div>
      </header>
      <main className="container">
        <h1>Results workspace</h1>
        <p className="intro">
          This setup preview checks whether the workspace can reach the school database.
        </p>
        <ReadinessStatus />
      </main>
    </>
  );
}
