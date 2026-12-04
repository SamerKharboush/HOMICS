import Link from "next/link";

export function WorkspaceCard({
  href,
  title,
  purpose,
}: {
  href: string;
  title: string;
  purpose: string;
}) {
  return (
    <Link href={href} className="panel" style={{ display: "block", textDecoration: "none", color: "inherit" }}>
      <h2 style={{ margin: "0 0 0.25rem", fontSize: "1.1rem" }}>{title}</h2>
      <span className="muted">{purpose}</span>
    </Link>
  );
}