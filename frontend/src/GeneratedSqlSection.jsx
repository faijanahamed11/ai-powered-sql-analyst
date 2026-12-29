import { Check, Code, Copy } from "lucide-react";

export default function GeneratedSqlSection({ sql, copied = false, onCopy }) {
  if (!sql) return null;

  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
      <div className="mb-4 flex items-center gap-2">
        <Code size={20} className="text-blue-400" />
        <h3 className="font-semibold">Generated SQL</h3>
        <button
          type="button"
          onClick={onCopy}
          aria-label="Copy SQL"
          className="ml-auto flex items-center gap-1.5 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 transition hover:border-blue-500 hover:text-blue-300"
        >
          {copied ? <Check size={14} /> : <Copy size={14} />}
          {copied ? "Copied" : "Copy SQL"}
        </button>
      </div>

      <pre className="overflow-x-auto rounded-xl bg-slate-950 p-4 text-sm leading-6 text-green-300">
        <code>{sql}</code>
      </pre>
    </section>
  );
}
