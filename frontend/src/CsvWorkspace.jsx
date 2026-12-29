import { useCallback, useEffect, useRef, useState } from "react";
import {
  BarChart3,
  CheckCircle2,
  CircleAlert,
  Database,
  Download,
  FileSpreadsheet,
  LoaderCircle,
  RefreshCw,
  Send,
  Sparkles,
  Table2,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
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
import { apiUrl } from "./apiConfig.js";
import GeneratedSqlSection from "./GeneratedSqlSection.jsx";

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const MAX_TOTAL_BYTES = 50 * 1024 * 1024;
const MAX_FILES = 10;
const ROWS_PER_PAGE = 20;

async function workspaceFetch(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    ...options,
    credentials: "include",
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      data.detail || `Request failed (HTTP ${response.status})`
    );
  }

  return data;
}

// Deduplicate mount-time session initialization (e.g. React StrictMode's
// double effect invocation in development).
let initPromise = null;

function ensureWorkspace() {
  if (!initPromise) {
    initPromise = workspaceFetch("/workspace", { method: "POST" }).finally(
      () => {
        initPromise = null;
      }
    );
  }

  return initPromise;
}

function uploadSingleFile(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("file", file);

    xhr.open("POST", apiUrl("/workspace/upload"));
    xhr.withCredentials = true;

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress(
          Math.min(99, Math.round((event.loaded / event.total) * 99))
        );
      }
    };

    xhr.onload = () => {
      let data = {};

      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        // Response was not JSON; handle via status code below.
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress(100);
        resolve(data);
      } else {
        reject(new Error(data.detail || `Upload failed (HTTP ${xhr.status})`));
      }
    };

    xhr.onerror = () =>
      reject(new Error("Could not connect to the backend."));

    xhr.send(formData);
  });
}

function formatSize(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function downloadCSV(result, filename = "workspace-results.csv") {
  if (!result || !result.rows?.length) return;

  const escapeCSV = (value) => {
    let text = value == null ? "" : String(value);
    if (/^[\s]*[=+\-@]/.test(text)) text = `'${text}`;
    return `"${text.replace(/"/g, '""')}"`;
  };

  const lines = [
    result.columns.map(escapeCSV).join(","),
    ...result.rows.map((row) =>
      result.columns.map((column) => escapeCSV(row[column])).join(",")
    ),
  ];

  const blob = new Blob(["\uFEFF" + lines.join("\n")], {
    type: "text/csv;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export default function CsvWorkspace() {
  const fileInputRef = useRef(null);
  const dragDepth = useRef(0);

  const [datasets, setDatasets] = useState([]);
  const [quota, setQuota] = useState(null);
  const [workspaceError, setWorkspaceError] = useState("");
  const [workspaceNotice, setWorkspaceNotice] = useState("");
  const [uploads, setUploads] = useState([]);
  const [dragActive, setDragActive] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [clearDialogOpen, setClearDialogOpen] = useState(false);
  const [clearing, setClearing] = useState(false);

  const [question, setQuestion] = useState("");
  const [askLoading, setAskLoading] = useState(false);
  const [askError, setAskError] = useState("");
  const [askResult, setAskResult] = useState(null);
  const [sqlCopied, setSqlCopied] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);

  useEffect(() => {
    if (!sqlCopied) return undefined;
    const timer = setTimeout(() => setSqlCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [sqlCopied]);

  const loadDatasets = useCallback(async () => {
    try {
      const data = await workspaceFetch("/workspace/datasets");
      setDatasets(data.datasets || []);
      setQuota(data.quota || null);
      setWorkspaceError("");
    } catch (err) {
      setDatasets([]);
      setQuota(null);
      setWorkspaceError(
        err.message === "Workspace session is missing or expired. Please start a workspace and upload CSV files."
          ? "Your workspace expired or was cleared. It will be recreated when you upload a CSV."
          : err.message || "Workspace unavailable."
      );
    }
  }, []);

  useEffect(() => {
    let active = true;

    (async () => {
      try {
        await ensureWorkspace();
        if (!active) return;
        setWorkspaceError("");
        await loadDatasets();
      } catch (err) {
        if (active) {
          setWorkspaceError(err.message || "Could not start workspace.");
        }
      }
    })();

    return () => {
      active = false;
    };
  }, [loadDatasets]);

  const updateUpload = (id, changes) => {
    setUploads((previous) =>
      previous.map((item) =>
        item.id === id ? { ...item, ...changes } : item
      )
    );
  };

  const remainingSlots = Math.max(
    0,
    (quota?.max_files ?? MAX_FILES) - (quota?.file_count ?? datasets.length)
  );
  const usedBytes = quota?.used_bytes ?? 0;
  const totalBytesLimit = quota?.max_total_bytes ?? MAX_TOTAL_BYTES;
  const storagePercent = Math.min(100, Math.round((usedBytes / totalBytesLimit) * 100));

  const uploadFiles = async (fileList) => {
    const files = Array.from(fileList || []);

    if (!files.length || isUploading) return;

    const entries = files.map((file, index) => ({
      id: `${Date.now()}-${index}-${file.name}`,
      name: file.name,
      size: file.size,
      status: "pending",
      progress: 0,
      message: "",
    }));

    setIsUploading(true);
    setWorkspaceNotice("");
    setUploads((previous) => [...entries, ...previous].slice(0, 30));

    try {
      // Upload one file at a time so each file gets its own progress and
      // a failed upload never blocks the remaining files.
      for (let index = 0; index < files.length; index += 1) {
        const file = files[index];
        const id = entries[index].id;

        if (!file.name.toLowerCase().endsWith(".csv")) {
          updateUpload(id, {
            status: "error",
            message: "Only .csv files are supported.",
          });
          continue;
        }

        if (file.size > (quota?.max_file_bytes ?? MAX_FILE_BYTES)) {
          updateUpload(id, {
            status: "error",
            message: "File exceeds the 10 MB per-file limit.",
          });
          continue;
        }

        updateUpload(id, { status: "uploading", progress: 5 });

        try {
          const data = await uploadSingleFile(file, (progress) =>
            updateUpload(id, { progress })
          );

          updateUpload(id, {
            status: "success",
            progress: 100,
            message: `${data.dataset?.row_count ?? 0} rows uploaded`,
          });
        } catch (err) {
          updateUpload(id, {
            status: "error",
            message: err.message || "Upload failed.",
          });
        }
      }

      await loadDatasets();
    } finally {
      setIsUploading(false);
    }
  };

  const handleFileInputChange = (event) => {
    uploadFiles(event.target.files);
    event.target.value = "";
  };

  const handleDragEnter = (event) => {
    event.preventDefault();
    dragDepth.current += 1;
    setDragActive(true);
  };

  const handleDragOver = (event) => {
    event.preventDefault();
  };

  const handleDragLeave = (event) => {
    event.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragActive(false);
  };

  const handleDrop = (event) => {
    event.preventDefault();
    dragDepth.current = 0;
    setDragActive(false);
    uploadFiles(event.dataTransfer.files);
  };

  const clearWorkspace = async () => {
    setClearing(true);
    setWorkspaceError("");
    setWorkspaceNotice("");

    try {
      await workspaceFetch("/workspace", { method: "DELETE" });

      // The cookie is now expired: reset local state without calling
      // GET /workspace/datasets (which would return 400 by design).
      setDatasets([]);
      setQuota(null);
      setUploads([]);
      setAskResult(null);
      setSqlCopied(false);
      setAskError("");
      setQuestion("");
      setClearDialogOpen(false);
      setWorkspaceNotice(
        "Workspace cleared. Your next upload will start a fresh 24-hour workspace."
      );
    } catch (err) {
      if (err.message.includes("missing or expired")) {
        setDatasets([]);
        setQuota(null);
        setAskResult(null);
        setClearDialogOpen(false);
        setWorkspaceNotice("Workspace was already empty or expired.");
      } else {
        setWorkspaceError(err.message || "Could not clear workspace.");
      }
    } finally {
      setClearing(false);
    }
  };

  const copyGeneratedSql = async () => {
    const sql = askResult?.generated_sql;
    if (!sql) return;

    let copied = false;

    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(sql);
        copied = true;
      } catch {
        // Fall through to the legacy selection-based copy path.
      }
    }

    if (!copied) {
      const textarea = document.createElement("textarea");
      textarea.value = sql;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        copied = Boolean(document.execCommand("copy"));
      } catch {
        copied = false;
      } finally {
        document.body.removeChild(textarea);
      }
    }

    setSqlCopied(copied);
  };

  const askWorkspace = async () => {
    const trimmed = question.trim();

    if (!trimmed || askLoading) return;

    setAskLoading(true);
    setAskError("");
    setAskResult(null);
    setSqlCopied(false);

    try {
      const data = await workspaceFetch("/workspace/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: trimmed }),
      });
      setAskResult(data);
      setCurrentPage(1);
    } catch (err) {
      setAskError(err.message || "Could not answer the question.");
    } finally {
      setAskLoading(false);
    }
  };

  const totalPages = Math.ceil((askResult?.rows.length || 0) / ROWS_PER_PAGE);
  const startIndex = (currentPage - 1) * ROWS_PER_PAGE;
  const paginatedRows = askResult?.rows.slice(
    startIndex,
    startIndex + ROWS_PER_PAGE
  ) || [];

  const chartData = (askResult?.rows || []).map((row) => {
    const formattedRow = {};
    askResult.columns.forEach((column) => {
      const value = row[column];
      formattedRow[column] =
        value !== null && value !== "" && !isNaN(Number(value))
          ? Number(value)
          : value;
    });
    return formattedRow;
  });

  const labelColumn = askResult?.columns.find((column) =>
    chartData.some((row) => typeof row[column] === "string")
  );
  const numericColumn = askResult?.columns.find((column) =>
    chartData.some((row) => typeof row[column] === "number")
  );
  const isTimeBased = labelColumn
    ? chartData.some((row) => /\b(19|20)\d{2}\b/.test(String(row[labelColumn])))
    : false;
  const chartType = isTimeBased ? "line" : chartData.length <= 6 ? "pie" : "bar";

  return (
    <div className="space-y-8">
      <div className="text-center">
        <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-blue-500/30 bg-blue-500/10 px-4 py-2 text-sm text-blue-300">
          <FileSpreadsheet size={16} />
          Isolated CSV Workspace
        </div>

        <h2 className="text-3xl font-bold tracking-tight">
          Upload CSVs. <span className="text-blue-400">Ask Your Own Data.</span>
        </h2>

        <p className="mt-3 text-slate-400">
          Select or drop multiple CSV files at once. Each file is uploaded
          separately into your private workspace.
        </p>
      </div>

      {workspaceError && (
        <div
          role="alert"
          className="mx-auto max-w-4xl rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-red-300"
        >
          {workspaceError}
        </div>
      )}

      {workspaceNotice && (
        <div
          role="status"
          className="mx-auto max-w-4xl rounded-xl border border-green-500/30 bg-green-500/10 p-4 text-green-300"
        >
          {workspaceNotice}
        </div>
      )}

      {/* Multi-file upload */}
      <section className="mx-auto max-w-4xl rounded-2xl border border-slate-700 bg-slate-900 p-6">
        <div className="mb-4 flex flex-wrap items-center gap-2 text-blue-400">
          <UploadCloud size={20} />
          <h3 className="font-semibold">Upload CSV Files</h3>
          <span className="ml-auto text-xs text-slate-400">
            {remainingSlots} file slots remaining
          </span>
        </div>

        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept=".csv,text/csv"
          onChange={handleFileInputChange}
          className="hidden"
          aria-label="Select CSV files"
        />

        <div
          onDragEnter={handleDragEnter}
          onDragOver={handleDragOver}
          onDragLeave={handleDragLeave}
          onDrop={handleDrop}
          className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 text-center transition ${
            dragActive
              ? "border-blue-400 bg-blue-500/10"
              : "border-slate-700 bg-slate-950/50 hover:border-blue-500/50"
          }`}
        >
          <UploadCloud size={32} className="mb-3 text-blue-400" />

          <p className="mb-1 font-medium">
            Drag and drop multiple CSV files here
          </p>

          <p className="mb-4 text-sm text-slate-400">
            or choose files from your device (up to 10 MB per file, 50 MB total)
          </p>

          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={isUploading || remainingSlots === 0}
            className="rounded-xl bg-blue-600 px-5 py-2.5 font-medium transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isUploading
              ? "Uploading…"
              : remainingSlots === 0
                ? "File limit reached"
                : "Choose CSV files"}
          </button>
        </div>

        <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-400">
          <div className="flex justify-between gap-2">
            <span>Workspace storage</span>
            <span>
              {formatSize(usedBytes)} / {formatSize(totalBytesLimit)}
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full rounded-full bg-blue-500"
              style={{ width: `${storagePercent}%` }}
            />
          </div>
          <p className="mt-2">
            Workspaces expire after 24 hours of inactivity and are cleaned up
            automatically.
          </p>
        </div>

        {uploads.length > 0 && (
          <div className="mt-5 space-y-2">
            <div className="flex items-center justify-between text-xs uppercase tracking-wide text-slate-500">
              <span>Upload activity</span>
              <button
                type="button"
                onClick={() => setUploads([])}
                className="flex items-center gap-1 text-slate-400 transition hover:text-slate-200"
              >
                <X size={14} />
                Clear
              </button>
            </div>

            {uploads.map((item) => (
              <div
                key={item.id}
                className="rounded-lg border border-slate-800 bg-slate-950 p-3"
              >
                <div className="flex items-center gap-3">
                  {item.status === "uploading" || item.status === "pending" ? (
                    <LoaderCircle
                      size={18}
                      className="shrink-0 animate-spin text-blue-400"
                    />
                  ) : item.status === "success" ? (
                    <CheckCircle2
                      size={18}
                      className="shrink-0 text-green-400"
                    />
                  ) : (
                    <CircleAlert
                      size={18}
                      className="shrink-0 text-red-400"
                    />
                  )}

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium">
                        {item.name}
                      </span>
                      <span className="shrink-0 text-xs text-slate-500">
                        {formatSize(item.size)}
                      </span>
                    </div>

                    <p
                      className={`text-xs ${
                        item.status === "error"
                          ? "text-red-300"
                          : item.status === "success"
                            ? "text-green-400"
                            : "text-slate-400"
                      }`}
                    >
                      {item.status === "uploading"
                        ? `Uploading… ${item.progress}%`
                        : item.message || "Waiting…"}
                    </p>
                  </div>
                </div>

                {(item.status === "uploading" || item.status === "pending") && (
                  <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                    <div
                      className="h-full rounded-full bg-blue-500 transition-all"
                      style={{ width: `${item.progress}%` }}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Registered datasets */}
      <section className="mx-auto max-w-4xl rounded-2xl border border-slate-800 bg-slate-900 p-6">
        <div className="mb-4 flex items-center gap-2">
          <Database size={20} className="text-blue-400" />
          <h3 className="font-semibold">Workspace Datasets</h3>

          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
            {datasets.length}
          </span>

          <button
            type="button"
            onClick={loadDatasets}
            className="flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 transition hover:border-blue-500 hover:bg-slate-800"
          >
            <RefreshCw size={14} />
            Refresh
          </button>

          <button
            type="button"
            onClick={() => setClearDialogOpen(true)}
            disabled={datasets.length === 0 || clearing}
            className="flex items-center gap-2 rounded-lg border border-red-500/40 px-3 py-1.5 text-xs text-red-300 transition hover:bg-red-500/10 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Trash2 size={14} />
            Clear Workspace
          </button>
        </div>

        {datasets.length === 0 ? (
          <p className="text-sm text-slate-400">
            No CSV datasets uploaded yet. Upload one or more CSV files above to
            get started.
          </p>
        ) : (
          <div className="space-y-3">
            {datasets.map((dataset) => (
              <div
                key={dataset.dataset_id}
                className="rounded-xl border border-slate-800 bg-slate-950 p-4"
              >
                <div className="flex flex-wrap items-center gap-3">
                  <FileSpreadsheet size={18} className="text-blue-400" />
                  <span className="font-medium">{dataset.filename}</span>
                  <span className="text-xs text-slate-400">
                    {dataset.row_count} rows
                  </span>
                </div>

                <div className="mt-3 flex flex-wrap gap-2">
                  {(dataset.columns || []).map((column) => (
                    <span
                      key={column.name}
                      className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-300"
                    >
                      {column.name}
                      <span className="ml-1 text-slate-500">
                        {column.type}
                      </span>
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {clearDialogOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="clear-workspace-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-xl">
            <h3 id="clear-workspace-title" className="text-lg font-semibold">
              Clear this workspace?
            </h3>
            <p className="mt-2 text-sm text-slate-400">
              This permanently deletes all uploaded CSV datasets and data in
              your current workspace. This cannot be undone.
            </p>
            <div className="mt-6 flex justify-end gap-3">
              <button
                type="button"
                onClick={() => setClearDialogOpen(false)}
                disabled={clearing}
                className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:bg-slate-800 disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={clearWorkspace}
                disabled={clearing}
                className="flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-red-500 disabled:opacity-50"
              >
                {clearing ? (
                  <LoaderCircle size={16} className="animate-spin" />
                ) : (
                  <Trash2 size={16} />
                )}
                {clearing ? "Clearing…" : "Yes, clear workspace"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Workspace question answering */}
      <section className="mx-auto max-w-4xl rounded-2xl border border-slate-700 bg-slate-900 p-4 shadow-xl">
        <label htmlFor="workspace-question" className="sr-only">
          Ask a question about your CSV datasets
        </label>
        <textarea
          id="workspace-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              askWorkspace();
            }
          }}
          placeholder="e.g. Show the top 5 customers by total spending..."
          className="min-h-24 w-full resize-none bg-transparent p-3 text-base outline-none placeholder:text-slate-500"
        />

        <div className="flex items-center justify-between border-t border-slate-800 pt-3">
          <span className="text-xs text-slate-500">
            Press Enter to ask about your CSV datasets
          </span>

          <button
            onClick={askWorkspace}
            disabled={askLoading || !question.trim() || datasets.length === 0}
            className="flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 font-medium transition hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {askLoading ? (
              <LoaderCircle className="animate-spin" size={18} />
            ) : (
              <Send size={18} />
            )}
            {askLoading ? "Analyzing..." : "Ask AI"}
          </button>
        </div>
      </section>

      {askError && (
        <div
          role="alert"
          className="mx-auto max-w-4xl rounded-xl border border-red-500/30 bg-red-500/10 p-4 text-red-300"
        >
          {askError}
        </div>
      )}

      {askResult && (
        <div className="mx-auto max-w-4xl space-y-6">
          <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
            <div className="mb-4 flex items-center gap-2 text-blue-400">
              <Sparkles size={20} />
              <h3 className="font-semibold">AI Analysis</h3>
            </div>

            <div className="leading-7 text-slate-200">
              <ReactMarkdown>
                {askResult.explanation || "No explanation available."}
              </ReactMarkdown>
            </div>
          </section>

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
                      <XAxis dataKey={labelColumn} stroke="#94a3b8" tick={{ fontSize: 12 }} />
                      <YAxis stroke="#94a3b8" />
                      <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", borderRadius: "10px", color: "#fff" }} />
                      <Legend />
                      <Line type="monotone" dataKey={numericColumn} stroke="#3b82f6" strokeWidth={3} dot={{ r: 4 }} />
                    </LineChart>
                  ) : chartType === "pie" ? (
                    <PieChart>
                      <Pie data={chartData} dataKey={numericColumn} nameKey={labelColumn} cx="50%" cy="50%" outerRadius={110} paddingAngle={3} label>
                        {chartData.map((entry, index) => {
                          const colors = ["#3b82f6", "#8b5cf6", "#06b6d4", "#10b981", "#f59e0b", "#ef4444"];
                          return <Cell key={`cell-${index}`} fill={colors[index % colors.length]} />;
                        })}
                      </Pie>
                      <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", borderRadius: "10px", color: "#fff" }} />
                      <Legend />
                    </PieChart>
                  ) : (
                    <BarChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#334155" />
                      <XAxis dataKey={labelColumn} stroke="#94a3b8" tick={{ fontSize: 12 }} />
                      <YAxis stroke="#94a3b8" />
                      <Tooltip contentStyle={{ backgroundColor: "#0f172a", border: "1px solid #334155", borderRadius: "10px", color: "#fff" }} />
                      <Legend />
                      <Bar dataKey={numericColumn} fill="#3b82f6" radius={[5, 5, 0, 0]} />
                    </BarChart>
                  )}
                </ResponsiveContainer>
              </div>
            </section>
          )}

          <section className="rounded-2xl border border-slate-800 bg-slate-900 p-6">
            <div className="mb-4 flex flex-wrap items-center gap-3">
              <Table2 size={20} className="text-blue-400" />
              <h3 className="font-semibold">Query Results</h3>

              <div className="ml-auto flex items-center gap-3">
                <span className="text-sm text-slate-400">
                  {askResult.rows.length} rows
                </span>
                <button
                  type="button"
                  onClick={() => downloadCSV(askResult)}
                  disabled={!askResult.rows.length}
                  className="flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 transition hover:border-blue-500 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <Download size={16} />
                  Download CSV
                </button>
              </div>
            </div>

            {askResult.rows.length > 0 ? (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead>
                      <tr className="border-b border-slate-700 text-slate-400">
                        {askResult.columns.map((column) => (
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
                          {askResult.columns.map((column) => (
                            <td key={column} className="px-4 py-3">
                              {row[column] == null
                                ? "—"
                                : String(row[column])}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
                  <span className="text-sm text-slate-400">
                    Showing {startIndex + 1}–{Math.min(startIndex + ROWS_PER_PAGE, askResult.rows.length)} of {askResult.rows.length} rows
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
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
                      type="button"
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

            {askResult.truncated && (
              <p className="mt-3 text-sm text-amber-400">
                Results were limited to the maximum allowed row count.
              </p>
            )}
          </section>

          <GeneratedSqlSection
            sql={askResult.generated_sql}
            copied={sqlCopied}
            onCopy={copyGeneratedSql}
          />
        </div>
      )}
    </div>
  );
}
