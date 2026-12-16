import { palette, space, radius, dashboardType } from "@formflex/design-tokens";
import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Copilot } from "@/components/Copilot";
import { AuthProvider } from "@/lib/auth";

import "./globals.css";

export const metadata: Metadata = { title: "FormFlex for Therapists" };

const vars = (scheme: "light" | "dark") =>
  Object.entries(palette[scheme])
    .map(([k, v]) => `--c-${k}:${v};`)
    .join("");

// Design tokens -> CSS variables, light and dark (UX-07, UX-11).
const tokenCss = `
:root{${vars("light")}
${Object.entries(space).map(([k, v]) => `--s-${k}:${v}px;`).join("")}
${Object.entries(radius).map(([k, v]) => `--r-${k}:${v}px;`).join("")}
${Object.entries(dashboardType).map(([k, v]) => `--t-${k}:${v}px;`).join("")}}
@media (prefers-color-scheme: dark){:root{${vars("dark")}}}
`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <style dangerouslySetInnerHTML={{ __html: tokenCss }} />
      </head>
      <body>
        <AuthProvider>
          <header className="topbar">
            <Link href="/" className="brand">FormFlex</Link>
            <nav>
              <Link href="/">Patients</Link>
              <Link href="/patients/new">Add patient</Link>
            </nav>
          </header>
          <main className="container">{children}</main>
          <Copilot />
        </AuthProvider>
      </body>
    </html>
  );
}
