import type { ReactNode } from "react";
import Diagram from "@/components/Diagram";

/** A document's text as headings, lists, tables, quotes, code and diagrams. Built as elements, never as markup:
 *  what an agent wrote is shown, not run. A link opens only an http(s) address or a place in this document. */

export type Heading = { id: string; text: string; level: number };
type Row = { indent: number; ordered: boolean; start: number; text: string; done: boolean | null };
type Align = "left" | "right" | "center" | undefined;

const LIST = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/;
const RULE = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/;
const SPLIT = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;
const INLINE = /(`[^`]+`|\*\*[^*]+?\*\*|~~[^~]+?~~|\*[^*\s](?:[^*]*[^*\s])?\*|\[[^\]]+\]\([^)\s]+\)|https?:\/\/[^\s<>)\]]+)/;

const plain = (s: string) => s.replace(/[`*~]/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1").trim();
const safe = (url: string) => /^https?:\/\//i.test(url) || url.startsWith("#");

export function inline(s: string, k: string): ReactNode[] {
  return s.split(INLINE).map((p, i) => {
    const key = `${k}.${i}`;
    if (!p) return null;
    if (p.startsWith("`") && p.endsWith("`") && p.length > 2) return <code key={key}>{p.slice(1, -1)}</code>;
    if (p.startsWith("**") && p.endsWith("**") && p.length > 4) return <strong key={key}>{inline(p.slice(2, -2), key)}</strong>;
    if (p.startsWith("~~") && p.endsWith("~~") && p.length > 4) return <del key={key}>{inline(p.slice(2, -2), key)}</del>;
    if (p.startsWith("*") && p.endsWith("*") && p.length > 2) return <em key={key}>{inline(p.slice(1, -1), key)}</em>;
    const link = p.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/);
    if (link) {
      return safe(link[2])
        ? <a key={key} href={link[2]} {...(link[2].startsWith("#") ? {} : { target: "_blank", rel: "noreferrer noopener" })}>{inline(link[1], key)}</a>
        : <span key={key}>{inline(link[1], key)}</span>;
    }
    if (/^https?:\/\//.test(p)) return <a key={key} href={p} target="_blank" rel="noreferrer noopener">{p}</a>;
    return p;
  });
}

function cells(line: string): string[] {
  const out: string[] = [];
  let cur = "", code = false;
  const s = line.trim().replace(/^\|/, "").replace(/\|\s*$/, "");
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === "`") code = !code;
    if (c === "\\" && s[i + 1] === "|") { cur += "|"; i++; continue; }
    if (c === "|" && !code) { out.push(cur.trim()); cur = ""; continue; }
    cur += c;
  }
  out.push(cur.trim());
  return out;
}

function List({ rows, k }: { rows: Row[]; k: string }) {
  // rows of one list, with deeper rows belonging to the row before them
  const base = Math.min(...rows.map((r) => r.indent));
  const items: { row: Row; kids: Row[] }[] = [];
  for (const r of rows) {
    if (r.indent <= base || !items.length) items.push({ row: r, kids: [] });
    else items[items.length - 1].kids.push(r);
  }
  const first = items[0].row;
  const body = items.map((it, i) => (
    <li key={i} className={it.row.done === null ? undefined : "check"}>
      {it.row.done !== null && <input type="checkbox" checked={it.row.done} readOnly disabled aria-label={it.row.done ? "done" : "not done"} />}
      {inline(it.row.text, `${k}.${i}`)}
      {it.kids.length > 0 && <List rows={it.kids} k={`${k}.${i}`} />}
    </li>
  ));
  return first.ordered ? <ol start={first.start}>{body}</ol> : <ul>{body}</ul>;
}

export function parse(text: string, room: string): { body: ReactNode[]; headings: Heading[] } {
  const out: ReactNode[] = [];
  const headings: Heading[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let para: string[] = [];
  const flush = (k: number) => { if (para.length) { out.push(<p key={`p${k}`}>{inline(para.join(" "), `p${k}`)}</p>); para = []; } };

  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];

    const fence = ln.match(/^\s*(`{3,}|~{3,})\s*([\w-]*)/);
    if (fence) {
      flush(i);
      const code: string[] = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) code.push(lines[i]);
      out.push(fence[2] === "mermaid" ? <Diagram key={`d${i}`} code={code.join("\n")} room={room} />
        : <pre key={`c${i}`} tabIndex={0}><code>{code.join("\n")}</code></pre>);
      continue;
    }

    const h = ln.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
    if (h) {
      flush(i);
      const level = Math.min(4, h[1].length);
      const id = `s${headings.length + 1}`;
      headings.push({ id, text: plain(h[2]), level });
      const T = (`h${level + 1}`) as "h2" | "h3" | "h4" | "h5";
      out.push(<T key={`h${i}`} id={id}>{inline(h[2], `h${i}`)}</T>);
      continue;
    }

    if (RULE.test(ln)) { flush(i); out.push(<hr key={`r${i}`} />); continue; }

    if (ln.includes("|") && i + 1 < lines.length && SPLIT.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      flush(i);
      const head = cells(ln);
      const align: Align[] = cells(lines[i + 1]).map((c) => (c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : undefined));
      const rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(cells(lines[i]));
      i--;
      // a column is at least as wide as its longest cell, up to a readable line: a wide table scrolls sideways
      const wide = head.map((c, j) => {
        const longest = Math.max(plain(c).length, ...rows.map((r) => plain(r[j] || "").length));
        return `${(Math.min(38, Math.max(5, longest)) * 0.56 + 1.6).toFixed(1)}em`;
      });
      out.push(
        <div key={`t${i}`} className="tablewrap" tabIndex={0} role="group" aria-label={`Table: ${head.map(plain).join(", ").slice(0, 120)}`}>
          <table>
            <thead><tr>{head.map((c, j) => <th key={j} scope="col" style={{ textAlign: align[j], minWidth: wide[j] }}>{inline(c, `t${i}h${j}`)}</th>)}</tr></thead>
            <tbody>{rows.map((r, a) => <tr key={a}>{head.map((_, j) => <td key={j} style={{ textAlign: align[j] }}>{inline(r[j] || "", `t${i}.${a}.${j}`)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }

    if (LIST.test(ln)) {
      flush(i);
      const rows: Row[] = [];
      for (; i < lines.length; i++) {
        const m = lines[i].match(LIST);
        if (m) {
          const box = m[4].match(/^\[([ xX])\]\s+(.*)$/);
          rows.push({ indent: m[1].replace(/\t/g, "    ").length, ordered: !!m[3], start: m[3] ? Number(m[3]) : 1,
            text: box ? box[2] : m[4], done: box ? box[1] !== " " : null });
        } else if (lines[i].trim() && /^\s{2,}/.test(lines[i]) && rows.length) {
          rows[rows.length - 1].text += ` ${lines[i].trim()}`;          // a line that goes on
        } else if (!lines[i].trim() && i + 1 < lines.length && LIST.test(lines[i + 1])) {
          continue;                                                       // a list with room between its lines
        } else break;
      }
      i--;
      out.push(<List key={`l${i}`} rows={rows} k={`l${i}`} />);
      continue;
    }

    if (/^\s*>/.test(ln)) {
      flush(i);
      const q: string[] = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) q.push(lines[i].replace(/^\s*>\s?/, ""));
      i--;
      out.push(<blockquote key={`q${i}`}>{parse(q.join("\n"), room).body}</blockquote>);
      continue;
    }

    if (!ln.trim()) { flush(i); continue; }
    para.push(ln.trim());
  }
  flush(lines.length);
  return { body: out, headings };
}
