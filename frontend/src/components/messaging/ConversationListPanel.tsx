"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  BellOff,
  Hash,
  MessageSquarePlus,
  Pin,
  Plus,
  Search,
  Users,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
  UserAvatar,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { cn, formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { ConversationSummary, EmployeeProfile } from "@/types/models";

export function ConversationListPanel({
  mode,
}: {
  mode: "direct" | "group" | "channel";
}) {
  const queryClient = useQueryClient();
  const selectedConversationId = useWorkspaceStore(
    (s) => s.selectedConversationId
  );
  const selectConversation = useWorkspaceStore((s) => s.selectConversation);
  const onlineUserIds = useWorkspaceStore((s) => s.onlineUserIds);
  const user = useWorkspaceStore((s) => s.user);

  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<
    "all" | "unread" | "pinned" | "archived"
  >("all");
  const [createOpen, setCreateOpen] = useState(false);

  // Create DM / Group / Channel modal states
  const [groupName, setGroupName] = useState("");
  const [groupDesc, setGroupDesc] = useState("");
  const [selectedMemberIds, setSelectedMemberIds] = useState<string[]>([]);

  const [channelName, setChannelName] = useState("");
  const [channelCategory, setChannelCategory] = useState("general");
  const [channelDesc, setChannelDesc] = useState("");
  const [channelPrivate, setChannelPrivate] = useState(false);
  const [channelAnnOnly, setChannelAnnOnly] = useState(false);

  const [modalError, setModalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const conversationsQuery = useQuery({
    queryKey: ["conversations", mode, filter, search],
    queryFn: () => {
      const params = new URLSearchParams();
      params.set("type", mode);
      if (filter === "unread") params.set("unread_only", "true");
      if (filter === "pinned") params.set("pinned_only", "true");
      if (filter === "archived") params.set("archived", "true");
      if (search.trim()) params.set("q", search.trim());
      return apiFetch<ConversationSummary[]>(
        `/api/conversations?${params.toString()}`
      );
    },
  });

  const directoryQuery = useQuery({
    queryKey: ["employees-picker"],
    queryFn: () =>
      apiFetch<{ items: EmployeeProfile[] }>("/api/employees?limit=100"),
    enabled: createOpen && mode !== "channel",
  });

  const startDirectChat = async (peerUserId: string) => {
    setSubmitting(true);
    setModalError(null);
    try {
      const conv = await apiFetch<ConversationSummary>(
        "/api/conversations/direct",
        {
          method: "POST",
          body: JSON.stringify({ peer_user_id: peerUserId }),
        }
      );
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      selectConversation(conv.id);
      setCreateOpen(false);
    } catch (err) {
      setModalError(err instanceof ApiError ? err.detail : "Failed to start chat.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setModalError(null);
    try {
      const grp = await apiFetch<{ conversation_id: string }>("/api/groups", {
        method: "POST",
        body: JSON.stringify({
          name: groupName,
          description: groupDesc || null,
          member_ids: selectedMemberIds,
        }),
      });
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      selectConversation(grp.conversation_id);
      setGroupName("");
      setGroupDesc("");
      setSelectedMemberIds([]);
      setCreateOpen(false);
    } catch (err) {
      setModalError(err instanceof ApiError ? err.detail : "Failed to create group.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCreateChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setModalError(null);
    try {
      const ch = await apiFetch<{ conversation_id: string }>("/api/channels", {
        method: "POST",
        body: JSON.stringify({
          name: channelName,
          category: channelCategory,
          description: channelDesc || null,
          is_private: channelPrivate,
          is_announcement_only: channelAnnOnly,
        }),
      });
      await queryClient.invalidateQueries({ queryKey: ["conversations"] });
      await queryClient.invalidateQueries({ queryKey: ["channels"] });
      selectConversation(ch.conversation_id);
      setChannelName("");
      setChannelDesc("");
      setCreateOpen(false);
    } catch (err) {
      setModalError(
        err instanceof ApiError ? err.detail : "Failed to create channel."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const headerTitle =
    mode === "direct"
      ? "Direct Messages"
      : mode === "group"
      ? "Team Groups"
      : "Channels";

  const items = conversationsQuery.data ?? [];

  return (
    <section
      aria-label={headerTitle}
      className="flex h-full w-full flex-col border-r border-line bg-surface md:w-80 lg:w-88 shrink-0"
    >
      <div className="border-b border-line p-3.5">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-ink">{headerTitle}</h2>
          <Button
            id={`new-${mode}-btn`}
            size="sm"
            onClick={() => {
              setModalError(null);
              setCreateOpen(true);
            }}
          >
            <Plus className="h-3.5 w-3.5" />
            <span>New</span>
          </Button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 h-4 w-4 text-muted" />
          <input
            type="search"
            aria-label={`Search ${headerTitle}`}
            placeholder={`Filter ${headerTitle.toLowerCase()}...`}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-9 w-full rounded-lg border border-line bg-elevated/60 pr-3 pl-8 text-xs text-ink placeholder:text-muted focus:border-brand focus:bg-surface focus:outline-none"
          />
        </div>

        <div className="mt-2.5 flex items-center gap-1">
          {(["all", "unread", "pinned", "archived"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setFilter(tab)}
              className={cn(
                "rounded-md px-2.5 py-1 text-[11px] font-medium capitalize transition",
                filter === tab
                  ? "bg-brand text-white"
                  : "text-muted hover:bg-elevated hover:text-ink"
              )}
            >
              {tab}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto pb-16 md:pb-2">
        {conversationsQuery.isLoading ? (
          <div className="space-y-2 p-3">
            {[1, 2, 3, 4].map((i) => (
              <div
                key={i}
                className="h-16 animate-pulse rounded-xl bg-elevated"
              />
            ))}
          </div>
        ) : items.length === 0 ? (
          <EmptyState
            icon={
              mode === "channel" ? (
                <Hash className="h-5 w-5" />
              ) : mode === "group" ? (
                <Users className="h-5 w-5" />
              ) : (
                <MessageSquarePlus className="h-5 w-5" />
              )
            }
            title={`No ${headerTitle.toLowerCase()} found`}
            description="Start a new conversation or adjust your active filter."
          />
        ) : (
          <ul className="divide-y divide-line/60">
            {items.map((conv) => {
              const selected = selectedConversationId === conv.id;
              const liveOnline = conv.peer_user_id
                ? Boolean(onlineUserIds[conv.peer_user_id]) || conv.peer_online
                : undefined;

              return (
                <li key={conv.id}>
                  <button
                    type="button"
                    onClick={() => selectConversation(conv.id)}
                    className={cn(
                      "flex w-full items-start gap-3 px-3.5 py-3 text-left transition",
                      selected
                        ? "bg-brand/10"
                        : "hover:bg-elevated/65"
                    )}
                  >
                    {conv.type === "channel" ? (
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-elevated text-brand">
                        <Hash className="h-4 w-4" />
                      </div>
                    ) : (
                      <UserAvatar
                        name={conv.title}
                        avatarUrl={conv.avatar_url}
                        isOnline={conv.type === "direct" ? liveOnline : undefined}
                        size="md"
                      />
                    )}

                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-semibold text-ink">
                          {conv.title}
                        </span>
                        <span className="shrink-0 text-[10px] text-muted">
                          {formatRelativeTime(conv.last_message_at)}
                        </span>
                      </div>

                      <div className="mt-0.5 flex items-center justify-between gap-2">
                        <p className="truncate text-[11px] text-muted">
                          {conv.last_message_preview ??
                            conv.subtitle ??
                            "No messages yet"}
                        </p>
                        <div className="flex shrink-0 items-center gap-1">
                          {conv.is_pinned ? (
                            <Pin className="h-3 w-3 text-brand" />
                          ) : null}
                          {conv.is_muted ? (
                            <BellOff className="h-3 w-3 text-muted" />
                          ) : null}
                          {conv.is_archived ? (
                            <Archive className="h-3 w-3 text-muted" />
                          ) : null}
                          {conv.unread_count > 0 ? (
                            <span className="flex h-4 min-w-4 items-center justify-center rounded-full bg-brand px-1 text-[10px] font-bold text-white">
                              {conv.unread_count}
                            </span>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* Create Direct Chat / Group / Channel Native Dialog */}
      <ModalDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title={
          mode === "direct"
            ? "Start Direct Conversation"
            : mode === "group"
            ? "Create Group Conversation"
            : "Create Channel"
        }
        description={
          mode === "direct"
            ? "Select a Sagittariuz colleague to message privately."
            : mode === "group"
            ? "Collaborate with project squads or department members."
            : "Structured communication space for announcements or topics."
        }
      >
        {modalError ? (
          <div className="mb-3 rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
            {modalError}
          </div>
        ) : null}

        {mode === "direct" ? (
          <div className="max-h-80 space-y-1.5 overflow-y-auto">
            {(directoryQuery.data?.items ?? [])
              .filter((emp) => emp.user_id !== user?.id)
              .map((emp) => (
                <button
                  key={emp.user_id}
                  type="button"
                  disabled={submitting}
                  onClick={() => startDirectChat(emp.user_id)}
                  className="flex w-full items-center justify-between rounded-lg border border-line p-2.5 text-left hover:bg-elevated"
                >
                  <div className="flex items-center gap-2.5">
                    <UserAvatar
                      name={emp.full_name}
                      avatarUrl={emp.avatar_url}
                      isOnline={emp.is_online}
                      size="sm"
                    />
                    <div>
                      <div className="text-xs font-semibold text-ink">
                        {emp.full_name}
                      </div>
                      <div className="text-[11px] text-muted">
                        {emp.designation} · {emp.department_name ?? "Sagittariuz"}
                      </div>
                    </div>
                  </div>
                  <Badge tone="brand">Message</Badge>
                </button>
              ))}
          </div>
        ) : null}

        {mode === "group" ? (
          <form onSubmit={handleCreateGroup} className="space-y-3.5">
            <div>
              <label
                htmlFor="new-group-name"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Group name
              </label>
              <Input
                id="new-group-name"
                required
                placeholder="e.g. Q1 Security Release Squad"
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="new-group-desc"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Description
              </label>
              <Input
                id="new-group-desc"
                placeholder="Purpose and milestones..."
                value={groupDesc}
                onChange={(e) => setGroupDesc(e.target.value)}
              />
            </div>
            <div>
              <div className="mb-1.5 text-xs font-medium text-ink">
                Add team members ({selectedMemberIds.length} selected)
              </div>
              <div className="max-h-48 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
                {(directoryQuery.data?.items ?? [])
                  .filter((emp) => emp.user_id !== user?.id)
                  .map((emp) => {
                    const checked = selectedMemberIds.includes(emp.user_id);
                    return (
                      <label
                        key={emp.user_id}
                        className="flex cursor-pointer items-center justify-between rounded-md px-2 py-1.5 text-xs hover:bg-elevated"
                      >
                        <span>
                          <strong className="font-medium text-ink">
                            {emp.full_name}
                          </strong>{" "}
                          <span className="text-muted">({emp.designation})</span>
                        </span>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setSelectedMemberIds((prev) =>
                              e.target.checked
                                ? [...prev, emp.user_id]
                                : prev.filter((id) => id !== emp.user_id)
                            )
                          }
                        />
                      </label>
                    );
                  })}
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button
                type="button"
                variant="ghost"
                onClick={() => setCreateOpen(false)}
              >
                Cancel
              </Button>
              <Button id="create-group-submit" type="submit" loading={submitting}>
                Create Group
              </Button>
            </div>
          </form>
        ) : null}

        {mode === "channel" ? (
          <form onSubmit={handleCreateChannel} className="space-y-3.5">
            <div>
              <label
                htmlFor="new-channel-name"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Channel name
              </label>
              <Input
                id="new-channel-name"
                required
                placeholder="e.g. Platform Architecture"
                value={channelName}
                onChange={(e) => setChannelName(e.target.value)}
              />
            </div>
            <div>
              <label
                htmlFor="new-channel-cat"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Category
              </label>
              <select
                id="new-channel-cat"
                value={channelCategory}
                onChange={(e) => setChannelCategory(e.target.value)}
                className="h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
              >
                <option value="general">General discussion</option>
                <option value="engineering">Engineering</option>
                <option value="marketing">Marketing</option>
                <option value="sales">Sales</option>
                <option value="projects">Projects</option>
                <option value="events">Events</option>
                <option value="hr_announcements">HR announcements</option>
                <option value="company_announcements">
                  Company-wide announcements
                </option>
              </select>
            </div>
            <div>
              <label
                htmlFor="new-channel-desc"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Description
              </label>
              <Input
                id="new-channel-desc"
                value={channelDesc}
                onChange={(e) => setChannelDesc(e.target.value)}
                placeholder="Channel topic and guidelines..."
              />
            </div>
            <div className="space-y-2 text-xs">
              <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2">
                <span>Private channel (invite-only)</span>
                <input
                  type="checkbox"
                  checked={channelPrivate}
                  onChange={(e) => setChannelPrivate(e.target.checked)}
                />
              </label>
              <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2">
                <span>Announcement-only (restrict posting to publishers)</span>
                <input
                  type="checkbox"
                  checked={channelAnnOnly}
                  onChange={(e) => setChannelAnnOnly(e.target.checked)}
                />
              </label>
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
                Create Channel
              </Button>
            </div>
          </form>
        ) : null}
      </ModalDialog>
    </section>
  );
}
