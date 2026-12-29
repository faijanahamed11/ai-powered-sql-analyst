import { useState } from "react";
import {
  Database,
  Send,
  Sparkles,
  Code,
  Table2,
  LoaderCircle,
  Download,
  BarChart3,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import CsvWorkspace from "./CsvWorkspace.jsx";
import { apiUrl } from "./apiConfig.js";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  LineChart,
  Line,
  PieChart,
  Pie,
  Cell,
  Legend,
} from "recharts";

function App() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [currentPage, setCurrentPage] = useState(1);
  const [mode, setMode] = useState("olist");

  const rowsPerPage = 20;

  // Download as csv feature
  const downloadCSV = () => {
    if (!result || !result.rows.length) return;
  
    const escapeCSV = (value) => {
      let text = value == null ? "" : String(value);
  
      // Prevent spreadsheet formula injection
      if (/^[\s]*[=+\-@]/.test(text)) {
        text = "'" + text;
      }
  
      return `"${text.replace(/"/g, '""')}"`;
    };
  
    const headers = result.columns.map(escapeCSV).join(",");
  
    const rows = result.rows.map((row) =>
      result.columns
        .map((column) => escapeCSV(row[column]))
        .join(",")
    );
  
    const csvContent = "\uFEFF" + [headers, ...rows].join("\n");
  
    const blob = new Blob([csvContent], {
      type: "text/csv;charset=utf-8;",
    });
  
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
  
    link.href = url;
    link.download = "nexus-sql-results.csv";
  
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  
    URL.revokeObjectURL(url);
  };

  // Pagination of tables greater than 20 rows
  const totalPages = Math.ceil(
    (result?.rows.length || 0) / rowsPerPage
  );
  
  const startIndex = (currentPage - 1) * rowsPerPage;
  
  const paginatedRows = result?.rows.slice(
    startIndex,
    startIndex + rowsPerPage
  ) || [];

  // Chart feature
  const chartData = (result?.rows || []).map((row) => {
    const formattedRow = {};
  
    result.columns.forEach((column) => {
      const value = row[column];
  
      formattedRow[column] =
        value !== null && value !== "" && !isNaN(Number(value))
          ? Number(value)
          : value;
    });
  
    return formattedRow;
  });
  
  const labelColumn = result?.columns.find((column) =>
    chartData.some((row) => typeof row[column] === "string")
  );
  
  const numericColumn = result?.columns.find((column) =>
    chartData.some((row) => typeof row[column] === "number")
  );
  
  const isTimeBased = labelColumn
    ? chartData.some((row) =>
        /\b(19|20)\d{2}\b/.test(String(row[labelColumn]))
      )
    : false;
  
  const chartType = isTimeBased
    ? "line"
    : chartData.length <= 6
      ? "pie"
      : "bar";

  const askQuestion = async () => {
    if (!question.trim()) return;

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const response = await fetch(apiUrl("/ask"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ question }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Something went wrong");
      }

      setResult(data);
      setCurrentPage(1);
    } catch (err) {
      setError(err.message || "Could not connect to the backend.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 px-6 py-5">
        <div className="mx-auto flex max-w-6xl items-center gap-3">
          <div className="rounded-xl bg-blue-600 p-2">
            <Database size={24} />
          </div>

          <div>
            <h1 className="text-xl font-bold">Nexus SQL Analyst</h1>
            <p className="text-sm text-slate-400">
              AI-powered database intelligence
            </p>
          </div>

          <div className="ml-auto flex items-center gap-1 rounded-xl border border-slate-800 bg-slate-900 p-1 text-sm">
            <button
              onClick={() => setMode("olist")}
              className={`rounded-lg px-3 py-1.5 transition ${
                mode === "olist"
                  ? "bg-blue-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              Olist Dashboard
            </button>
            <button
              onClick={() => setMode("workspace")}
              className={`rounded-lg px-3 py-1.5 transition ${
                mode === "workspace"
                  ? "bg-blue-600 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              CSV Workspace
            </button>
          </div>

          <div className="ml-4 flex items-center gap-2 text-sm text-green-400">
            <span className="h-2 w-2 rounded-full bg-green-400" />
            AI Analyst
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-12">
        {mode === "olist" ? (
        <>
        <div className="mb-10 text-center">
          <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-blue-500/30 bg-blue-500/10 px-4 py-2 text-sm text-blue-300">
            <Sparkles size={16} />
            Ask your database anything
          </div>

          <h2 className="text-4xl font-bold tracking-tight">
            Your Data. <span className="text-blue-400">Your Questions.</span>
          </h2>

          <p className="mt-3 text-slate-400">
            Get insights from your database using natural language.
          </p>
        </div>

        <div className="mx-auto max-w-3xl rounded-2xl border border-slate-700 bg-slate-900 p-4 shadow-xl">
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                askQuestion();
              }
            }}
            placeholder="e.g. Show the top 5 product categories by number of products..."
            className="min-h-24 w-full resize-none bg-transparent p-3 text-base outline-none placeholder:text-slate-500"
          />

          <div className="flex items-center justify-between border-t border-slate-800 pt-3">
            <span className="text-xs text-slate-500">
              Press Enter to ask
            </span>

            <button
              onClick={askQuestion}
              disabled={loading || !question.trim()}
              className="flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 font-medium transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? (
                <LoaderCircle className="animate-spin" size={18} />
              ) : (
                <Send size={18} />
              )}
              {loading ? "Analyzing..." : "Ask AI"}
            </button>
          </div>
        </div>

        {error && (
          <div className="mx-auto mt-6 max-w-3xl rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-red-300">
            {error}
          </div>
        )}

        {result && (
          <div className="mt-10 space-y-6">
            {/* AI Analysis */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
              <div className="mb-4 flex items-center gap-2 text-blue-400">
                <Sparkles size={20} />
                <h3 className="font-semibold">AI Analysis</h3>
              </div>

              <div className="leading-7 text-slate-200">
                <ReactMarkdown
                  components={{
                    p: ({ children }) => (
                      <p className="mb-3 last:mb-0">{children}</p>
                    ),
                    strong: ({ children }) => (
                      <strong className="font-bold text-white">
                        {children}
                      </strong>
                    ),
                    em: ({ children }) => (
                      <em className="italic text-slate-300">{children}</em>
                    ),
                    ol: ({ children }) => (
                      <ol className="mb-4 list-decimal space-y-2 pl-6">
                        {children}
                      </ol>
                    ),
                    ul: ({ children }) => (
                      <ul className="mb-4 list-disc space-y-2 pl-6">
                        {children}
                      </ul>
                    ),
                    li: ({ children }) => <li>{children}</li>,
                    h1: ({ children }) => (
                      <h1 className="mb-3 text-xl font-bold text-white">
                        {children}
                      </h1>
                    ),
                    h2: ({ children }) => (
                      <h2 className="mb-3 text-lg font-bold text-white">
                        {children}
                      </h2>
                    ),
                    h3: ({ children }) => (
                      <h3 className="mb-2 font-semibold text-white">
                        {children}
                      </h3>
                    ),
                  }}
                >
                  {result.explanation || "No explanation available."}
                </ReactMarkdown>
              </div>
            </section>



          {/* Automatic Data Visualization */}
          {chartData.length > 0 && labelColumn && numericColumn && (
            <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
              <div className="mb-6 flex items-center gap-2">
                <BarChart3 size={20} className="text-blue-400" />
                <h3 className="font-semibold">Data Visualization</h3>

                <span className="ml-auto rounded-full bg-blue-500/10 px-3 py-1 text-xs text-blue-300">
                  Auto-generated
                </span>
              </div>

              <div className="h-80 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  {chartType === "line" ? (
                    <LineChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                      <XAxis
                        dataKey={labelColumn}
                        stroke="#94a3b8"
                        tick={{ fontSize: 12 }}
                      />
                      <YAxis stroke="#94a3b8" />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0f172a",
                          border: "1px solid #334155",
                          borderRadius: "10px",
                          color: "#fff",
                        }}
                      />
                      <Legend />
                      <Line
                        type="monotone"
                        dataKey={numericColumn}
                        stroke="#3b82f6"
                        strokeWidth={3}
                        dot={{ r: 4 }}
                        activeDot={{ r: 7 }}
                      />
                    </LineChart>
                  ) : chartType === "pie" ? (
                    <PieChart>
                      <Pie
                        data={chartData}
                        dataKey={numericColumn}
                        nameKey={labelColumn}
                        cx="50%"
                        cy="50%"
                        outerRadius={110}
                        paddingAngle={3}
                        label
                      >
                        {chartData.map((entry, index) => {
                          const colors = [
                            "#3b82f6",
                            "#8b5cf6",
                            "#06b6d4",
                            "#10b981",
                            "#f59e0b",
                            "#ef4444",
                          ];

                          return (
                            <Cell
                              key={`cell-${index}`}
                              fill={colors[index % colors.length]}
                            />
                          );
                        })}
                      </Pie>
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0f172a",
                          border: "1px solid #334155",
                          borderRadius: "10px",
                          color: "#fff",
                        }}
                      />
                      <Legend />
                    </PieChart>
                  ) : (
                    <BarChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                      <XAxis
                        dataKey={labelColumn}
                        stroke="#94a3b8"
                        tick={{ fontSize: 12 }}
                      />
                      <YAxis stroke="#94a3b8" />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#0f172a",
                          border: "1px solid #334155",
                          borderRadius: "10px",
                          color: "#fff",
                        }}
                      />
                      <Legend />
                      <Bar
                        dataKey={numericColumn}
                        fill="#3b82f6"
                        radius={[5, 5, 0, 0]}
                      />
                    </BarChart>
                  )}
                </ResponsiveContainer>
              </div>

              <p className="mt-3 text-center text-xs text-slate-500">
                Showing {numericColumn} by {labelColumn}
              </p>
            </section>
          )}


            {/* Query Results */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
              <div className="mb-4 flex flex-wrap items-center gap-3">
                <Table2 size={20} className="text-blue-400" />
                <h3 className="font-semibold">Query Results</h3>

                <div className="ml-auto flex items-center gap-3">
                  <span className="text-sm text-slate-400">
                    {result.rows.length} rows
                  </span>

                  <button
                    onClick={downloadCSV}
                    disabled={!result.rows.length}
                    className="flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 transition hover:border-blue-500 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Download size={16} />
                    Download CSV
                  </button>
                </div>
              </div>

              {result.rows.length > 0 ? (
                <>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead>
                        <tr className="border-b border-slate-700 text-slate-400">
                          {result.columns.map((column) => (
                            <th key={column} className="px-4 py-3 font-medium">
                              {column}
                            </th>
                          ))}
                        </tr>
                      </thead>

                      <tbody>
                        {paginatedRows.map((row, index) => (
                          <tr
                            key={startIndex + index}
                            className="border-b border-slate-800 last:border-0 hover:bg-slate-800/50"
                          >
                            {result.columns.map((column) => (
                              <td key={column} className="px-4 py-3">
                                {row[column] == null ? "—" : String(row[column])}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* Pagination Controls */}
                  <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
                    <span className="text-sm text-slate-400">
                      Showing {startIndex + 1}–{Math.min(startIndex + rowsPerPage, result.rows.length)} of {result.rows.length} rows
                    </span>

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setCurrentPage((page) => page - 1)}
                        disabled={currentPage === 1}
                        className="rounded-lg border border-slate-700 px-3 py-2 text-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        Previous
                      </button>

                      <span className="px-2 text-sm text-slate-300">
                        Page {currentPage} of {totalPages}
                      </span>

                      <button
                        onClick={() => setCurrentPage((page) => page + 1)}
                        disabled={currentPage === totalPages}
                        className="rounded-lg border border-slate-700 px-3 py-2 text-sm transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                </>
              ) : (
                <p className="text-slate-400">No matching records found.</p>
              )}

              {result.truncated && (
                <p className="mt-3 text-sm text-amber-400">
                  Results were limited to the maximum allowed row count.
                </p>
              )}
            </section>


            {/* Generated SQL */}
            <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
              <div className="mb-4 flex items-center gap-2">
                <Code size={20} className="text-blue-400" />
                <h3 className="font-semibold">Generated SQL</h3>
              </div>

              <pre className="overflow-x-auto rounded-xl bg-slate-950 p-4 text-sm leading-6 text-green-300">
                <code>{result.generated_sql}</code>
              </pre>
            </section>
          </div>
        )}
        </>
        ) : (
          <CsvWorkspace />
        )}
      </main>
    </div>
  );
}

export default App;
