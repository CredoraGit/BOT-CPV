/** Placeholder for screens that are built in later steps. */
export function ComingPage({ title, step }: { title: string; step: number }) {
  return (
    <>
      <title>{`${title} — Credora CPV`}</title>
      <h1 className="page-title">{title}</h1>
      <section className="mt-4 rounded-lg bg-surface-card p-6 shadow-card">
        <p className="text-ink-muted">This screen is built in step {step} of the plan.</p>
      </section>
    </>
  );
}
