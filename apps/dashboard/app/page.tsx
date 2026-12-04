import { WorkspaceCard } from "@/components/WorkspaceCard";

const WORKSPACES = [
  {
    href: "/atlas",
    title: "Single-cell Atlas",
    purpose: "Cell populations, QC, heterogeneity (P4).",
  },
  {
    href: "/targets",
    title: "Target Discovery",
    purpose: "Nomination, tiers, dossiers (P4).",
  },
  {
    href: "/pgx",
    title: "Pharmacogenomics",
    purpose: "Star alleles, diplotypes, phenotypes, population atlas (P5).",
  },
  {
    href: "/adverse-events",
    title: "Adverse-event Explorer",
    purpose: "ADE evidence and provenance (P5).",
  },
  {
    href: "/hcc-risk",
    title: "HCC Risk Research",
    purpose: "Cohorts, imaging, RNA features, survival, validation (P6).",
  },
  {
    href: "/evidence",
    title: "Evidence Graph",
    purpose: "Cross-engine traceable exploration.",
  },
];

export default function Home() {
  return (
    <>
      <h1>HepatoOmics Intelligence</h1>
      <p className="muted">
        Six workspaces over the v1 API. Pick one to begin.
      </p>
      <div>
        {WORKSPACES.map((w) => (
          <WorkspaceCard key={w.href} {...w} />
        ))}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1.1rem" }}>Shared</h2>
        <p className="muted">
          Jobs and model cards are shared across every workspace.{" "}
          <a href="/jobs" style={{ color: "var(--accent)" }}>
            Jobs
          </a>{" "}
          ·{" "}
          <a href="/model-cards" style={{ color: "var(--accent)" }}>
            Model Cards
          </a>
        </p>
      </div>
    </>
  );
}