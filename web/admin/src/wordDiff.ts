// Word-level difference between two texts, for the compare screen. A
// longest-common-subsequence over words: recipe steps are short, so the
// quadratic table stays small (a 60-word step is 3,600 cells).

export interface Piece {
  text: string;
  kind: "same" | "removed" | "added";
}

const MAX_WORDS = 400;

export function wordDiff(before: string, after: string): { old: Piece[]; new: Piece[] } {
  const a = before.split(/(\s+)/).filter(Boolean);
  const b = after.split(/(\s+)/).filter(Boolean);
  if (a.length > MAX_WORDS || b.length > MAX_WORDS) {
    return {
      old: [{ text: before, kind: "removed" }],
      new: [{ text: after, kind: "added" }],
    };
  }
  const table: number[][] = Array.from({ length: a.length + 1 }, () =>
    new Array<number>(b.length + 1).fill(0),
  );
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      const row = table[i] as number[];
      const next = table[i + 1] as number[];
      row[j] =
        a[i] === b[j] ? (next[j + 1] ?? 0) + 1 : Math.max(next[j] ?? 0, row[j + 1] ?? 0);
    }
  }
  const old: Piece[] = [];
  const now: Piece[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      push(old, a[i] as string, "same");
      push(now, b[j] as string, "same");
      i++;
      j++;
    } else if ((table[i + 1]?.[j] ?? 0) >= (table[i]?.[j + 1] ?? 0)) {
      push(old, a[i] as string, "removed");
      i++;
    } else {
      push(now, b[j] as string, "added");
      j++;
    }
  }
  for (; i < a.length; i++) push(old, a[i] as string, "removed");
  for (; j < b.length; j++) push(now, b[j] as string, "added");
  return { old: tidy(old), new: tidy(now) };
}

// Joins runs of one kind, and keeps a space between two changed words inside
// the change, so "finely chop" reads as one highlight.
function push(pieces: Piece[], text: string, kind: Piece["kind"]): void {
  const last = pieces[pieces.length - 1];
  if (last && (last.kind === kind || (/^\s+$/.test(text) && last.kind !== "same"))) {
    last.text += text;
  } else {
    pieces.push({ text, kind });
  }
}

// A space that ended a change belongs to the unchanged text after it, so a
// highlight never ends in a blank.
function tidy(pieces: Piece[]): Piece[] {
  const out: Piece[] = [];
  for (const piece of pieces) {
    const last = out[out.length - 1];
    if (piece.kind === "same" && last && last.kind !== "same") {
      const blank = /\s+$/.exec(last.text)?.[0] ?? "";
      if (blank && blank !== last.text) {
        last.text = last.text.slice(0, -blank.length);
        out.push({ text: blank + piece.text, kind: "same" });
        continue;
      }
    }
    out.push({ ...piece });
  }
  return out;
}
