// Everything anyone did in the admin (approved mockup "audit-log"), newest
// first, from audit_log. Written once and never changed: the page only reads.

import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import { api, auditParams } from "./api";
import { when } from "./format";
import type { AuditEntry, AuditFilters } from "./types";

const PAGE = 50;

// How each action reads, and its colour on the page.
const ACTIONS: Record<string, { label: string; tone?: string }> = {
  import: { label: "Imported from Git" },
  "start draft": { label: "Started draft" },
  "save draft": { label: "Saved draft" },
  "discard draft": { label: "Discarded draft" },
  "carry draft": { label: "Updated to new version" },
  "check carry": { label: "Looked at update" },
  open: { label: "Opened changeset" },
  rename: { label: "Renamed changeset" },
  "add recipe": { label: "Added recipe" },
  "remove recipe": { label: "Removed recipe" },
  "add ingredient": { label: "Added ingredient" },
  "remove ingredient": { label: "Removed ingredient" },
  check: { label: "Checked" },
  submit: { label: "Submitted", tone: "sub" },
  withdraw: { label: "Withdrew", tone: "ref" },
  "confirm looser line": { label: "Ticked looser line", tone: "tick" },
  "request publish": { label: "Publish requested", tone: "sub" },
  "retry publish": { label: "Publish retried", tone: "sub" },
  publish: { label: "Published", tone: "pub" },
};

function actionLabel(action: string): string {
  return ACTIONS[action]?.label ?? action;
}

function target(entry: AuditEntry): string {
  if (entry.entity === "recipe") return `/recipes/${entry.entity_id}`;
  if (entry.entity === "changeset") return `/changesets/${entry.entity_id}`;
  return "";
}

// One line under the item: the version, the changeset, and the detail that
// says most (a reason, a publish number).
function describe(entry: AuditEntry): string {
  const bits: string[] = [];
  if (entry.version !== null && entry.entity !== "changeset") {
    bits.push(`v${String(entry.version)}`);
  }
  if (entry.entity !== "changeset" && entry.changeset_title) {
    bits.push(`changeset “${entry.changeset_title}”`);
  }
  const detail = entry.detail;
  if (typeof detail.publish === "number") bits.push(`publish #${String(detail.publish)}`);
  if (typeof detail.reason === "string" && detail.reason) bits.push(`“${detail.reason}”`);
  return bits.join(" · ");
}

export function AuditLog() {
  const [typed, setTyped] = useState("");
  const [filters, setFilters] = useState<AuditFilters>({
    person: "",
    action: "",
    days: "30",
    q: "",
  });

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setFilters((now) => ({ ...now, q: typed.trim() }));
    }, 250);
    return () => {
      window.clearTimeout(timer);
    };
  }, [typed]);

  const choices = useQuery({ queryKey: ["audit-filters"], queryFn: api.auditFilters });
  const log = useInfiniteQuery({
    queryKey: ["audit-log", filters],
    queryFn: ({ pageParam }) => api.auditLog(filters, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) =>
      last.length === PAGE ? last[last.length - 1]?.id : undefined,
    placeholderData: keepPreviousData,
  });
  const entries = log.data?.pages.flat() ?? [];
  const csv = `/api/audit-log.csv?${new URLSearchParams(auditParams(filters)).toString()}`;

  return (
    <>
      <header className="head">
        <div>
          <h1>Audit log</h1>
          <p className="sub">
            Everything anyone did in the admin, newest first. Written once and never
            changed: not even the owner can edit or delete a line.
          </p>
        </div>
        <div className="actions">
          <a className="btn" href={csv} download>
            Download CSV
          </a>
        </div>
      </header>

      <div className="tools">
        <label className="search">
          <span aria-hidden="true">⌕</span>
          <input
            type="search"
            placeholder="Find a recipe, ingredient or changeset"
            aria-label="Find a recipe, ingredient or changeset"
            value={typed}
            maxLength={100}
            onChange={(event) => {
              setTyped(event.target.value);
            }}
          />
        </label>
        <label className="filter">
          <span>Person</span>
          <select
            value={filters.person}
            onChange={(event) => {
              setFilters((now) => ({ ...now, person: event.target.value }));
            }}
          >
            <option value="">Everyone</option>
            {(choices.data?.people ?? []).map((person) => (
              <option key={person} value={person}>
                {person}
              </option>
            ))}
          </select>
        </label>
        <label className="filter">
          <span>Action</span>
          <select
            value={filters.action}
            onChange={(event) => {
              setFilters((now) => ({ ...now, action: event.target.value }));
            }}
          >
            <option value="">All</option>
            {(choices.data?.actions ?? []).map((action) => (
              <option key={action} value={action}>
                {actionLabel(action)}
              </option>
            ))}
          </select>
        </label>
        <label className="filter">
          <span>When</span>
          <select
            value={filters.days}
            onChange={(event) => {
              setFilters((now) => ({ ...now, days: event.target.value }));
            }}
          >
            <option value="1">Last day</option>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="365">Last year</option>
            <option value="">All time</option>
          </select>
        </label>
      </div>

      <div className="card tablewrap">
        {log.isError ? (
          <p className="empty" role="alert">
            The audit log didn’t load. Reload the page to try again.
          </p>
        ) : log.isPending ? (
          <p className="empty">Loading…</p>
        ) : entries.length === 0 ? (
          <p className="empty">Nothing in the log matches.</p>
        ) : (
          <table className="loglist" aria-busy={log.isFetching}>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Who</th>
                <th scope="col">Action</th>
                <th scope="col">What</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => {
                const link = target(entry);
                const tone = ACTIONS[entry.action]?.tone;
                const line = describe(entry);
                return (
                  <tr key={entry.id}>
                    <td className="when">{when(entry.at)}</td>
                    <td>{entry.actor}</td>
                    <td>
                      <span className={tone ? `act ${tone}` : "act"}>
                        {actionLabel(entry.action)}
                      </span>
                    </td>
                    <td>
                      {link ? (
                        <Link className="rname" to={link}>
                          <b>{entry.name}</b>
                        </Link>
                      ) : (
                        <b>{entry.name}</b>
                      )}
                      {entry.entity === "ingredient" ? " (ingredient)" : ""}
                      <small>{line || "\u00a0"}</small>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
      {log.hasNextPage ? (
        <p className="more">
          <button
            type="button"
            className="btn"
            disabled={log.isFetchingNextPage}
            onClick={() => {
              void log.fetchNextPage();
            }}
          >
            {log.isFetchingNextPage ? "Loading…" : "Show older"}
          </button>
        </p>
      ) : null}
      <p className="sub logfoot">
        Each line links to its recipe or changeset. The admin’s database login can read
        this log and add to it, never change it.
      </p>
    </>
  );
}
