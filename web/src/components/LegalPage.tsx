import type { ReactNode } from "react";

import { SiteNav } from "@/components/SiteNav";

export function LegalPage({
  title,
  summary,
  effective = "5 October 2026",
  children,
}: {
  title: string;
  summary: string;
  /** Pass null for pages that are not policies, such as About. */
  effective?: string | null;
  children: ReactNode;
}) {
  return (
    <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col gap-8 px-4 py-8 sm:px-6 lg:py-10">
      <SiteNav />
      <header className="border-b border-border pb-6">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h1>
        <p className="mt-3 max-w-3xl text-sm leading-6 text-muted-foreground">{summary}</p>
        {effective ? <p className="mt-3 text-xs text-muted-foreground">Effective {effective}</p> : null}
      </header>
      <article className="legal-copy space-y-8 text-sm leading-7 text-muted-foreground">{children}</article>
    </main>
  );
}

export function LegalSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h2 className="text-xl font-semibold text-foreground">{title}</h2>
      {children}
    </section>
  );
}
