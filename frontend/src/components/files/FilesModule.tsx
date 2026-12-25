"use client";

import React, { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Film,
  FolderOpen,
  HardDrive,
  Image as ImageIcon,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch, uploadFileWithProgress } from "@/lib/api";
import { formatBytes, formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { FileLibraryItem } from "@/types/models";

const FORMAT_FILTERS = [
  "",
  "pdf",
  "docx",
  "xlsx",
  "pptx",
  "png",
  "jpg",
  "mp4",
  "mp3",
  "zip",
];

export function FilesModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const [tab, setTab] = useState<"recent" | "shared" | "mine">("recent");
  const [search, setSearch] = useState("");
  const [extFilter, setExtFilter] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [previewItem, setPreviewItem] = useState<FileLibraryItem | null>(null);

  const filesQuery = useQuery({
    queryKey: ["files-library", tab, search, extFilter],
    queryFn: () => {
      const p = new URLSearchParams();
      p.set("tab", tab);
      if (search.trim()) p.set("q", search.trim());
      if (extFilter) p.set("extension", extFilter);
      return apiFetch<{
        items: FileLibraryItem[];
        total: number;
        my_storage_used_bytes: number;
      }>(`/api/files?${p.toString()}`);
    },
  });

  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (!selected || selected.length === 0) return;
    setError(null);

    for (const f of Array.from(selected)) {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("visibility_scope", "company");
      try {
        setProgress(5);
        await uploadFileWithProgress("/api/files/upload", fd, (pct) =>
          setProgress(pct)
        );
        await queryClient.invalidateQueries({ queryKey: ["files-library"] });
      } catch (err) {
        setError(err instanceof ApiError ? err.detail : "Upload failed.");
      } finally {
        setProgress(null);
      }
    }
    e.target.value = "";
  };

  const handleDelete = async (id: string) => {
    await apiFetch(`/api/files/${id}`, { method: "DELETE" });
    await queryClient.invalidateQueries({ queryKey: ["files-library"] });
  };

  const items = filesQuery.data?.items ?? [];
  const usedBytes = filesQuery.data?.my_storage_used_bytes ?? 0;

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-6xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Files & Media Library
            </h1>
            <p className="text-xs text-muted">
              Private S3 bucket storage with MIME/magic-byte verification, malware scanning, and signed URLs.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-xs">
              <HardDrive className="h-4 w-4 text-brand" />
              <span className="text-muted">My usage:</span>
              <strong className="font-semibold text-ink">
                {formatBytes(usedBytes)}
              </strong>
            </div>
            <Button
              id="upload-company-file-btn"
              onClick={() => inputRef.current?.click()}
            >
              <Upload className="h-4 w-4" />
              <span>Upload File</span>
            </Button>
            <input
              ref={inputRef}
              type="file"
              accept=".pdf,.docx,.xlsx,.pptx,.png,.jpg,.jpeg,.mp4,.mp3,.zip"
              multiple
              hidden
              onChange={handleUpload}
            />
          </div>
        </header>

        {progress !== null ? (
          <div className="rounded-xl border border-line bg-surface p-3">
            <div className="mb-1 flex justify-between text-xs">
              <span>Uploading & scanning file...</span>
              <span>{progress}%</span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-elevated">
              <div
                className="h-full bg-brand transition-all"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        ) : null}

        {error ? (
          <div className="rounded-xl border border-danger/30 bg-danger/10 px-4 py-2.5 text-xs text-danger">
            {error}
          </div>
        ) : null}

        {/* Filters */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex gap-1 rounded-xl border border-line bg-surface p-1">
            {(
              [
                ["recent", "Recent Files"],
                ["shared", "Shared With Me"],
                ["mine", "My Uploads"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  tab === key
                    ? "bg-brand text-white"
                    : "text-muted hover:text-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute top-2.5 left-2.5 h-4 w-4 text-muted" />
              <Input
                placeholder="Search filenames..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="h-9 w-56 pl-8 text-xs"
              />
            </div>
            <select
              value={extFilter}
              onChange={(e) => setExtFilter(e.target.value)}
              aria-label="Filter file format"
              className="h-9 rounded-lg border border-line-strong bg-surface px-2.5 text-xs text-ink"
            >
              {FORMAT_FILTERS.map((fmt) => (
                <option key={fmt} value={fmt}>
                  {fmt ? fmt.toUpperCase() : "All Formats"}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* File Grid */}
        {items.length === 0 ? (
          <EmptyState
            icon={<FolderOpen className="h-6 w-6" />}
            title="No files match your filter"
            description="Upload PDFs, Office documents, images, videos, audio, or ZIP archives."
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((f) => {
              const isImg = f.mime_type.startsWith("image/");
              const isVid = f.mime_type.startsWith("video/");
              return (
                <div
                  key={f.id}
                  className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4 transition hover:border-brand/50"
                >
                  <div>
                    <div className="mb-3 flex items-start justify-between gap-2">
                      <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-elevated text-brand">
                        {isImg ? (
                          <ImageIcon className="h-5 w-5" />
                        ) : isVid ? (
                          <Film className="h-5 w-5" />
                        ) : ["xlsx", "csv"].includes(f.extension) ? (
                          <FileSpreadsheet className="h-5 w-5" />
                        ) : (
                          <FileText className="h-5 w-5" />
                        )}
                      </div>
                      <Badge tone="success">
                        <ShieldCheck className="mr-1 h-3 w-3" />
                        {f.scan_status}
                      </Badge>
                    </div>

                    <h3 className="truncate text-sm font-semibold text-ink">
                      {f.original_name}
                    </h3>
                    <p className="mt-0.5 text-xs text-muted">
                      {f.extension.toUpperCase()} · {formatBytes(f.size_bytes)} ·{" "}
                      {f.conversation_title ?? "Company Library"}
                    </p>
                    <p className="mt-1 text-[11px] text-muted">
                      By {f.uploader_name} · {formatRelativeTime(f.created_at)}
                    </p>
                  </div>

                  <div className="mt-4 flex items-center justify-between border-t border-line pt-3">
                    <div className="flex gap-1.5">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setPreviewItem(f)}
                      >
                        <Eye className="h-3.5 w-3.5" />
                        <span>Preview</span>
                      </Button>
                      <a
                        href={f.download_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex h-8 items-center gap-1 rounded-lg bg-brand px-3 text-xs font-medium text-white hover:bg-brand-hover"
                      >
                        <Download className="h-3.5 w-3.5" />
                        <span>Download</span>
                      </a>
                    </div>
                    {f.uploader_id === user?.id ||
                    user?.roles.includes("super_admin") ? (
                      <button
                        type="button"
                        aria-label={`Delete ${f.original_name}`}
                        onClick={() => void handleDelete(f.id)}
                        className="rounded-lg p-1.5 text-muted hover:bg-elevated hover:text-danger"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* File Preview Modal */}
      <ModalDialog
        open={Boolean(previewItem)}
        onClose={() => setPreviewItem(null)}
        title={previewItem?.original_name ?? "File Preview"}
        description={
          previewItem
            ? `${previewItem.mime_type} · ${formatBytes(previewItem.size_bytes)}`
            : undefined
        }
        maxWidthClass="max-w-3xl"
      >
        {previewItem ? (
          <div className="space-y-3">
            {previewItem.mime_type.startsWith("image/") ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={previewItem.preview_url}
                alt={previewItem.original_name}
                className="mx-auto max-h-[60dvh] rounded-xl object-contain"
              />
            ) : previewItem.mime_type.startsWith("video/") ? (
              <video
                controls
                src={previewItem.preview_url}
                className="mx-auto max-h-[60dvh] w-full rounded-xl"
              />
            ) : previewItem.mime_type.startsWith("audio/") ? (
              <audio
                controls
                src={previewItem.preview_url}
                className="w-full"
              />
            ) : previewItem.extension === "pdf" ? (
              <iframe
                title={previewItem.original_name}
                src={previewItem.preview_url}
                className="h-[60dvh] w-full rounded-xl border border-line"
              />
            ) : (
              <div className="rounded-xl border border-line bg-elevated p-6 text-center text-xs text-muted">
                Direct browser preview is available for images, video, audio, and PDF documents. Download this{" "}
                <strong>{previewItem.extension.toUpperCase()}</strong> file below.
              </div>
            )}
            <div className="flex justify-end">
              <a
                href={previewItem.download_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-9 items-center gap-2 rounded-lg bg-brand px-4 text-xs font-medium text-white hover:bg-brand-hover"
              >
                <Download className="h-4 w-4" />
                <span>Download Signed Copy</span>
              </a>
            </div>
          </div>
        ) : null}
      </ModalDialog>
    </div>
  );
}
