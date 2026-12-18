import React, { useRef, useState } from "react";
import { AlertCircle, FileSpreadsheet, FolderOpen, Loader2, Trash2, UploadCloud, X } from "lucide-react";
import { apiUrl } from "../lib/api";

export default function DatasetModal({ open, onClose, onUploaded, storageBackend, hasActiveCustom }) {
  const [files, setFiles] = useState([]);
  const [datasetName, setDatasetName] = useState("");
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);

  if (!open) return null;

  const addFiles = (fileList) => {
    const incoming = Array.from(fileList || []).filter((f) => f.name.toLowerCase().endsWith(".csv"));
    if (incoming.length === 0) {
      setError("Please select one or more .csv files (or a folder containing .csv files).");
      return;
    }
    setError(null);
    setFiles((prev) => {
      const existingNames = new Set(prev.map((p) => p.name));
      return [...prev, ...incoming.filter((f) => !existingNames.has(f.name))];
    });

    // Auto-fill dataset name from folder name if a folder was selected
    const firstRel = incoming[0]?.webkitRelativePath;
    if (firstRel && firstRel.includes("/") && !datasetName.trim()) {
      setDatasetName(firstRel.split("/")[0]);
    }
  };

  const removeFile = (name) => {
    setFiles((prev) => prev.filter((f) => f.name !== name));
  };

  const handleUpload = async (e) => {
    e.preventDefault();
    if (files.length === 0) {
      setError("Add at least one CSV file or folder to upload.");
      return;
    }
    setUploading(true);
    setError(null);

    try {
      const formData = new FormData();
      files.forEach((f) => formData.append("files", f, f.name));
      if (datasetName.trim()) {
        formData.append("dataset_name", datasetName.trim());
      }

      const resp = await fetch(apiUrl("/api/datasets/upload"), {
        method: "POST",
        body: formData,
      });
      const payload = await resp.json();
      if (!resp.ok) {
        throw new Error(payload.detail || "Upload failed.");
      }
      setFiles([]);
      setDatasetName("");
      onUploaded(payload);
      onClose();
    } catch (err) {
      setError(err.message || "Unexpected upload error.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/35 backdrop-blur-xs p-4">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white shadow-xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-200">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Upload Dataset (Files or Folder)</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Backend storage:{" "}
              <span className="font-medium text-slate-700">
                {storageBackend === "supabase_postgres" ? "Supabase PostgreSQL" : "Local Backend SQLite"}
              </span>
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleUpload} className="p-5 space-y-4">
          <div className="rounded-lg border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs text-amber-900 leading-relaxed">
            <strong>Auto-Scrap Policy:</strong>{" "}
            {hasActiveCustom
              ? "Uploading a new dataset folder automatically deletes the previous dataset from backend storage before loading this one."
              : "Any uploaded dataset is automatically deleted from backend storage whenever you swap to a new dataset or click Scrap Dataset."}
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">
              Dataset Name (optional)
            </label>
            <input
              type="text"
              value={datasetName}
              onChange={(e) => setDatasetName(e.target.value)}
              placeholder="e.g., Acme Corp Q4"
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:border-sky-500 focus:ring-2 focus:ring-sky-500/20"
            />
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragOver(false);
              addFiles(e.dataTransfer.files);
            }}
            className={`rounded-xl border-2 border-dashed p-5 text-center transition-colors ${
              dragOver
                ? "border-sky-500 bg-sky-50/70"
                : "border-slate-200 bg-slate-50/60"
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv"
              multiple
              className="hidden"
              onChange={(e) => addFiles(e.target.files)}
            />
            <input
              ref={folderInputRef}
              type="file"
              webkitdirectory=""
              directory=""
              multiple
              className="hidden"
              onChange={(e) => addFiles(e.target.files)}
            />
            <UploadCloud className="w-7 h-7 text-sky-600 mx-auto mb-2" />
            <p className="text-xs font-medium text-slate-700">
              Drag &amp; drop <code className="font-mono">.csv</code> files here, or choose:
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-slate-100 text-slate-700 border border-slate-200 shadow-sm"
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-sky-600" />
                Select CSV Files
              </button>
              <button
                type="button"
                onClick={() => folderInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-white hover:bg-slate-100 text-slate-700 border border-slate-200 shadow-sm"
              >
                <FolderOpen className="w-3.5 h-3.5 text-amber-600" />
                Select Folder
              </button>
            </div>
            <p className="text-[11px] text-slate-500 mt-2">
              All CSVs in the folder become queryable SQL tables with auto-inferred join keys
            </p>
          </div>

          {files.length > 0 && (
            <div className="max-h-36 overflow-y-auto space-y-1.5">
              {files.map((f) => (
                <div
                  key={f.name}
                  className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                >
                  <span className="flex items-center gap-2 text-slate-800 truncate">
                    <FileSpreadsheet className="w-4 h-4 text-emerald-600 shrink-0" />
                    <span className="truncate font-mono">{f.name}</span>
                    <span className="text-slate-400">({(f.size / 1024).toFixed(1)} KB)</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => removeFile(f.name)}
                    className="text-slate-400 hover:text-rose-600 p-1"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}

          {error && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              disabled={uploading}
              className="px-3.5 py-2 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-100 border border-slate-200"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={uploading || files.length === 0}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-medium bg-sky-600 hover:bg-sky-500 disabled:bg-slate-200 disabled:text-slate-400 text-white shadow-sm"
            >
              {uploading ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Ingesting &amp; Indexing...
                </>
              ) : (
                <>
                  <UploadCloud className="w-3.5 h-3.5" />
                  Upload &amp; Activate
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
