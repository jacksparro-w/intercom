"use client";

import React, { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bookmark,
  ExternalLink,
  Folder,
  Lock,
  Pin,
  Plus,
  Search,
  Tag,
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
import { formatRelativeTime } from "@/lib/utils";
import type { FileLibraryItem, PocketEntry } from "@/types/models";

export function PocketModule() {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [selectedFolder, setSelectedFolder] = useState("");
  const [selectedTag, setSelectedTag] = useState("");
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);

  const [itemType, setItemType] = useState<
    "note" | "link" | "document" | "image"
  >("note");
  const [title, setTitle] = useState("");
  const [folder, setFolder] = useState("General");
  const [tagsText, setTagsText] = useState("");
  const [content, setContent] = useState("");
  const [url, setUrl] = useState("");
  const [uploadedFile, setUploadedFile] = useState<FileLibraryItem | null>(
    null
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pocketQuery = useQuery({
    queryKey: ["pocket", selectedFolder, selectedTag, search],
    queryFn: () => {
      const p = new URLSearchParams();
      if (selectedFolder) p.set("folder", selectedFolder);
      if (selectedTag) p.set("tag", selectedTag);
      if (search.trim()) p.set("q", search.trim());
      return apiFetch<{
        items: PocketEntry[];
        folders: string[];
        tags: string[];
      }>(`/api/pocket?${p.toString()}`);
    },
  });

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setError(null);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("visibility_scope", "pocket");
    try {
      const up = await uploadFileWithProgress<FileLibraryItem>(
        "/api/files/upload",
        fd
      );
      setUploadedFile(up);
      if (!title) setTitle(up.original_name);
      setItemType(up.mime_type.startsWith("image/") ? "image" : "document");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "File upload failed.");
    }
    e.target.value = "";
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const tags = tagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      await apiFetch("/api/pocket", {
        method: "POST",
        body: JSON.stringify({
          item_type: itemType,
          folder: folder || "General",
          tags,
          title,
          content,
          url: url || null,
          file_id: uploadedFile?.id ?? null,
        }),
      });
      setTitle("");
      setContent("");
      setUrl("");
      setTagsText("");
      setUploadedFile(null);
      setCreateOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["pocket"] });
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Save failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const togglePin = async (item: PocketEntry) => {
    await apiFetch(`/api/pocket/${item.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_pinned: !item.is_pinned }),
    });
    await queryClient.invalidateQueries({ queryKey: ["pocket"] });
  };

  const deleteItem = async (id: string) => {
    await apiFetch(`/api/pocket/${id}`, { method: "DELETE" });
    await queryClient.invalidateQueries({ queryKey: ["pocket"] });
  };

  const items = pocketQuery.data?.items ?? [];
  const folders = pocketQuery.data?.folders ?? [];
  const tags = pocketQuery.data?.tags ?? [];

  return (
    <div className="flex flex-1 overflow-hidden bg-canvas pb-16 md:pb-0">
      {/* Folders & Tags Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col border-r border-line bg-surface p-4 md:flex">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Bookmark className="h-4 w-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">My Pocket</h2>
          </div>
          <Badge tone="success">
            <Lock className="mr-1 h-3 w-3" />
            Owner-Only
          </Badge>
        </div>

        <Button
          id="new-pocket-item-btn"
          size="sm"
          onClick={() => setCreateOpen(true)}
          className="mb-4 w-full"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>Save to Pocket</span>
        </Button>

        <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
          Folders
        </div>
        <div className="space-y-1 text-xs">
          <button
            type="button"
            onClick={() => setSelectedFolder("")}
            className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 ${
              selectedFolder === ""
                ? "bg-brand/10 font-semibold text-brand"
                : "text-ink hover:bg-elevated"
            }`}
          >
            <Folder className="h-3.5 w-3.5" />
            <span>All Items</span>
          </button>
          {folders.map((f) => (
            <button
              key={f}
              type="button"
              onClick={() => setSelectedFolder(f)}
              className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 ${
                selectedFolder === f
                  ? "bg-brand/10 font-semibold text-brand"
                  : "text-ink hover:bg-elevated"
              }`}
            >
              <Folder className="h-3.5 w-3.5" />
              <span className="truncate">{f}</span>
            </button>
          ))}
        </div>

        {tags.length > 0 ? (
          <>
            <div className="mt-5 mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
              Tags
            </div>
            <div className="flex flex-wrap gap-1.5">
              {tags.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() =>
                    setSelectedTag((cur) => (cur === t ? "" : t))
                  }
                  className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${
                    selectedTag === t
                      ? "border-brand bg-brand text-white"
                      : "border-line bg-elevated text-ink"
                  }`}
                >
                  <Tag className="h-2.5 w-2.5" />
                  <span>{t}</span>
                </button>
              ))}
            </div>
          </>
        ) : null}
      </aside>

      {/* Main Pocket Items Area */}
      <div className="flex-1 overflow-y-auto p-6">
        <div className="mx-auto max-w-4xl space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-lg font-semibold text-ink">
                Pocket — Private Personal Storage
              </h1>
              <p className="text-xs text-muted">
                Personal notes, bookmarked links, saved messages, and private documents accessible exclusively by you.
              </p>
            </div>
            <Button
              size="sm"
              onClick={() => setCreateOpen(true)}
              className="md:hidden"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>New Item</span>
            </Button>
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-muted" />
            <Input
              placeholder="Search your private notes, links, and documents..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9"
            />
          </div>

          {items.length === 0 ? (
            <EmptyState
              icon={<Bookmark className="h-6 w-6" />}
              title="Your Pocket is empty"
              description="Save personal notes, links, documents, images, or star important messages here."
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {items.map((item) => (
                <article
                  key={item.id}
                  className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4"
                >
                  <div>
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Badge tone="brand">{item.folder}</Badge>
                        <Badge tone="neutral">{item.item_type}</Badge>
                      </div>
                      <span className="text-[11px] text-muted">
                        {formatRelativeTime(item.updated_at)}
                      </span>
                    </div>

                    <h3 className="text-sm font-semibold text-ink">
                      {item.title}
                    </h3>
                    {item.content ? (
                      <p className="mt-1.5 whitespace-pre-wrap text-xs text-muted line-clamp-4">
                        {item.content}
                      </p>
                    ) : null}

                    {item.url ? (
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-brand hover:underline"
                      >
                        <ExternalLink className="h-3.5 w-3.5" />
                        <span className="truncate">{item.url}</span>
                      </a>
                    ) : null}

                    {item.file_url ? (
                      <div className="mt-2">
                        {item.item_type === "image" ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img
                            src={item.file_url}
                            alt={item.title}
                            className="max-h-36 rounded-lg object-cover"
                          />
                        ) : (
                          <a
                            href={item.file_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs font-medium text-brand underline"
                          >
                            Open {item.file_name ?? "Document"}
                          </a>
                        )}
                      </div>
                    ) : null}

                    {item.tags.length > 0 ? (
                      <div className="mt-2.5 flex flex-wrap gap-1">
                        {item.tags.map((t) => (
                          <span
                            key={t}
                            className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-muted"
                          >
                            #{t}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  <div className="mt-3 flex justify-end gap-1 border-t border-line pt-2">
                    <button
                      type="button"
                      title={item.is_pinned ? "Unpin" : "Pin"}
                      onClick={() => void togglePin(item)}
                      className={`rounded p-1.5 hover:bg-elevated ${
                        item.is_pinned ? "text-brand" : "text-muted"
                      }`}
                    >
                      <Pin className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      title="Delete"
                      onClick={() => void deleteItem(item.id)}
                      className="rounded p-1.5 text-muted hover:bg-elevated hover:text-danger"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Create Pocket Item Modal */}
      <ModalDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Save Item to Private Pocket"
        description="Only you can access items stored in your Pocket."
      >
        <form onSubmit={handleCreate} className="space-y-3">
          {error ? (
            <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
              {error}
            </div>
          ) : null}

          <div className="flex gap-1.5">
            {(["note", "link", "document"] as const).map((t) => (
              <Button
                key={t}
                type="button"
                size="sm"
                variant={itemType === t ? "primary" : "outline"}
                onClick={() => setItemType(t)}
              >
                {t.toUpperCase()}
              </Button>
            ))}
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-ink">
              Title
            </label>
            <Input
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Quarterly Architecture Notes"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-ink">
                Folder
              </label>
              <Input
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
                placeholder="General"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-ink">
                Tags (comma-separated)
              </label>
              <Input
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
                placeholder="security, specs"
              />
            </div>
          </div>

          {itemType === "link" ? (
            <div>
              <label className="mb-1 block text-xs font-medium text-ink">
                URL
              </label>
              <Input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://..."
              />
            </div>
          ) : null}

          {itemType === "document" || itemType === "image" ? (
            <div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => fileRef.current?.click()}
              >
                <Upload className="h-3.5 w-3.5" />
                <span>
                  {uploadedFile
                    ? uploadedFile.original_name
                    : "Choose File / Image"}
                </span>
              </Button>
              <input
                ref={fileRef}
                type="file"
                hidden
                onChange={handleFileUpload}
              />
            </div>
          ) : null}

          <div>
            <label className="mb-1 block text-xs font-medium text-ink">
              Notes / Content
            </label>
            <textarea
              rows={4}
              value={content}
              onChange={(e) => setContent(e.target.value)}
              placeholder="Write private notes..."
              className="w-full rounded-xl border border-line-strong bg-surface p-3 text-sm text-ink"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setCreateOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" loading={submitting}>
              Save to Pocket
            </Button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
