"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  FileText,
  Hash,
  Megaphone,
  MessageSquare,
  Search,
  User,
  Users,
  Video,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import { Badge, Input } from "@/components/ui/Primitives";
import { apiFetch } from "@/lib/api";
import { formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { Department, FileLibraryItem } from "@/types/models";

interface GlobalSearchPayload {
  query: string;
  employees: Array<{
    user_id: string;
    full_name: string;
    employee_code: string;
    designation: string;
    department_name: string | null;
    email: string;
  }>;
  direct_messages: Array<{
    id: string;
    conversation_id: string;
    sender_name: string;
    content: string;
    created_at: string;
  }>;
  group_messages: Array<{
    id: string;
    conversation_id: string;
    sender_name: string;
    content: string;
    created_at: string;
  }>;
  channels: Array<{
    id: string;
    conversation_id: string;
    name: string;
    slug: string;
    category: string;
  }>;
  files: FileLibraryItem[];
  announcements: Array<{
    id: string;
    conversation_id: string;
    sender_name: string;
    content: string;
    created_at: string;
  }>;
  meetings: Array<{
    id: string;
    title: string;
    meeting_code: string;
    status: string;
    scheduled_start: string;
  }>;
}

export function GlobalSearchModal() {
  const open = useWorkspaceStore((s) => s.globalSearchOpen);
  const setOpen = useWorkspaceStore((s) => s.setGlobalSearchOpen);
  const setActiveModule = useWorkspaceStore((s) => s.setActiveModule);
  const selectConversation = useWorkspaceStore((s) => s.selectConversation);

  const [query, setQuery] = useState("");
  const [deptId, setDeptId] = useState("");
  const [fileType, setFileType] = useState("");
  const [dateFrom, setDateFrom] = useState("");

  const deptsQuery = useQuery({
    queryKey: ["departments"],
    queryFn: () => apiFetch<Department[]>("/api/departments"),
    enabled: open,
  });

  const searchQuery = useQuery({
    queryKey: ["global-search", query, deptId, fileType, dateFrom],
    queryFn: () => {
      const p = new URLSearchParams();
      p.set("q", query.trim());
      if (deptId) p.set("department_id", deptId);
      if (fileType) p.set("file_type", fileType);
      if (dateFrom) p.set("date_from", new Date(dateFrom).toISOString());
      return apiFetch<GlobalSearchPayload>(`/api/search?${p.toString()}`);
    },
    enabled: open && query.trim().length >= 1,
  });

  const jumpToConversation = (
    mod: "chats" | "groups" | "channels",
    convId: string
  ) => {
    setActiveModule(mod);
    selectConversation(convId);
    setOpen(false);
  };

  const data = searchQuery.data;

  return (
    <ModalDialog
      open={open}
      onClose={() => setOpen(false)}
      title="Global Workspace Search"
      description="Search across permitted messages, colleagues, channels, files, announcements, and meetings."
      maxWidthClass="max-w-2xl"
    >
      <div className="space-y-4">
        <div className="relative">
          <Search className="pointer-events-none absolute top-3 left-3 h-4 w-4 text-muted" />
          <Input
            id="global-search-input"
            autoFocus
            placeholder="Search anything in Sagittariuz Connect..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="pl-9"
          />
        </div>

        <div className="grid grid-cols-3 gap-2 text-xs">
          <select
            value={deptId}
            onChange={(e) => setDeptId(e.target.value)}
            aria-label="Filter by department"
            className="h-9 rounded-lg border border-line-strong bg-surface px-2 text-ink"
          >
            <option value="">All Departments</option>
            {(deptsQuery.data ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>

          <select
            value={fileType}
            onChange={(e) => setFileType(e.target.value)}
            aria-label="Filter by file type"
            className="h-9 rounded-lg border border-line-strong bg-surface px-2 text-ink"
          >
            <option value="">All File Types</option>
            <option value="pdf">PDF</option>
            <option value="docx">DOCX</option>
            <option value="xlsx">XLSX</option>
            <option value="png">PNG</option>
            <option value="mp4">MP4</option>
          </select>

          <Input
            type="date"
            aria-label="From date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            className="h-9 text-xs"
          />
        </div>

        {data ? (
          <div className="max-h-96 space-y-4 overflow-y-auto text-xs">
            {data.employees.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <User className="h-3.5 w-3.5" />
                  <span>Employees ({data.employees.length})</span>
                </div>
                <div className="space-y-1">
                  {data.employees.map((e) => (
                    <button
                      key={e.user_id}
                      type="button"
                      onClick={() => {
                        setActiveModule("directory");
                        setOpen(false);
                      }}
                      className="flex w-full items-center justify-between rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <span className="font-medium text-ink">
                        {e.full_name} ({e.employee_code})
                      </span>
                      <span className="text-muted">{e.designation}</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {data.channels.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <Hash className="h-3.5 w-3.5" />
                  <span>Channels ({data.channels.length})</span>
                </div>
                <div className="space-y-1">
                  {data.channels.map((ch) => (
                    <button
                      key={ch.id}
                      type="button"
                      onClick={() =>
                        jumpToConversation("channels", ch.conversation_id)
                      }
                      className="flex w-full items-center justify-between rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <span className="font-medium text-ink">#{ch.slug}</span>
                      <Badge tone="brand">{ch.category}</Badge>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {data.announcements.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <Megaphone className="h-3.5 w-3.5" />
                  <span>Announcements ({data.announcements.length})</span>
                </div>
                <div className="space-y-1">
                  {data.announcements.map((a) => (
                    <button
                      key={a.id}
                      type="button"
                      onClick={() =>
                        jumpToConversation("channels", a.conversation_id)
                      }
                      className="w-full rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <div className="font-semibold text-ink">
                        {a.sender_name} · {formatRelativeTime(a.created_at)}
                      </div>
                      <p className="truncate text-muted">{a.content}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {data.direct_messages.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <MessageSquare className="h-3.5 w-3.5" />
                  <span>Direct Messages ({data.direct_messages.length})</span>
                </div>
                <div className="space-y-1">
                  {data.direct_messages.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() =>
                        jumpToConversation("chats", m.conversation_id)
                      }
                      className="w-full rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <div className="font-semibold text-ink">
                        {m.sender_name} · {formatRelativeTime(m.created_at)}
                      </div>
                      <p className="truncate text-muted">{m.content}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {data.group_messages.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <Users className="h-3.5 w-3.5" />
                  <span>Group Messages ({data.group_messages.length})</span>
                </div>
                <div className="space-y-1">
                  {data.group_messages.map((m) => (
                    <button
                      key={m.id}
                      type="button"
                      onClick={() =>
                        jumpToConversation("groups", m.conversation_id)
                      }
                      className="w-full rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <div className="font-semibold text-ink">
                        {m.sender_name} · {formatRelativeTime(m.created_at)}
                      </div>
                      <p className="truncate text-muted">{m.content}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}

            {data.files.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <FileText className="h-3.5 w-3.5" />
                  <span>Files & Documents ({data.files.length})</span>
                </div>
                <div className="space-y-1">
                  {data.files.map((f) => (
                    <a
                      key={f.id}
                      href={f.download_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center justify-between rounded-lg border border-line px-3 py-2 hover:bg-elevated"
                    >
                      <span className="font-medium text-ink">
                        {f.original_name}
                      </span>
                      <Badge tone="neutral">{f.extension.toUpperCase()}</Badge>
                    </a>
                  ))}
                </div>
              </div>
            ) : null}

            {data.meetings.length > 0 ? (
              <div>
                <div className="mb-1.5 flex items-center gap-1.5 font-semibold text-muted">
                  <Video className="h-3.5 w-3.5" />
                  <span>Meetings ({data.meetings.length})</span>
                </div>
                <div className="space-y-1">
                  {data.meetings.map((mt) => (
                    <button
                      key={mt.id}
                      type="button"
                      onClick={() => {
                        setActiveModule("meetings");
                        setOpen(false);
                      }}
                      className="flex w-full items-center justify-between rounded-lg border border-line px-3 py-2 text-left hover:bg-elevated"
                    >
                      <span className="font-medium text-ink">{mt.title}</span>
                      <span className="font-mono text-muted">
                        {mt.meeting_code}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </ModalDialog>
  );
}
