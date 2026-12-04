import Link from "next/link";
import { Banner } from "@/components/Banner";
import "./globals.css";

export const metadata = {
  title: "HepatoOmics Intelligence — Research Dashboard",
  description: "Research and decision support only.",
};

const NAV = [
  { href: "/", label: "Home" },
  { href: "/atlas", label: "Atlas" },
  { href: "/targets", label: "Targets" },
  { href: "/pgx", label: "PGx" },
  { href: "/adverse-events", label: "Adverse Events" },
  { href: "/hcc-risk", label: "HCC Risk" },
  { href: "/evidence", label: "Evidence" },
  { href: "/jobs", label: "Jobs" },
  { href: "/model-cards", label: "Model Cards" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Banner />
        <header className="header">
          <nav className="nav">
            {NAV.map((n) => (
              <Link key={n.href} href={n.href} className="navlink">
                {n.label}
              </Link>
            ))}
          </nav>
        </header>
        <main className="main">{children}</main>
      </body>
    </html>
  );
}