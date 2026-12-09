const STATUS: Record<string, { label: string; tone: string }> = {
  published: { label: "Published", tone: "pub" },
  superseded: { label: "Superseded", tone: "sup" },
  draft: { label: "Draft", tone: "draft" },
  in_review: { label: "In review", tone: "warn" },
  rejected: { label: "Rejected", tone: "stop" },
  live: { label: "Live", tone: "pub" },
  retired: { label: "Retired", tone: "sup" },
};

export function StatusChip({ status, version }: { status: string; version?: number }) {
  const known = STATUS[status] ?? { label: status, tone: "ghost" };
  return (
    <span className={`chip ${known.tone}`}>
      {known.tone === "pub" ? <span aria-hidden="true">● </span> : null}
      {known.label}
      {version !== undefined ? ` v${version}` : ""}
    </span>
  );
}
