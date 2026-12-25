"use client";

import React, { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  BellOff,
  BookmarkPlus,
  Check,
  CheckCheck,
  Copy,
  CornerUpRight,
  Download,
  Edit3,
  FileText,
  Flag,
  MapPin,
  MessageCircle,
  MessageSquare,
  Phone,
  Pin,
  Reply,
  Search,
  Settings2,
  ShieldBan,
  SmilePlus,
  Star,
  Trash2,
  Video,
} from "lucide-react";
import { MessageComposer } from "@/components/messaging/MessageComposer";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
  UserAvatar,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch } from "@/lib/api";
import { cn, formatBytes, formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type {
  ConversationSummary,
  EmployeeProfile,
  FileLibraryItem,
  GroupDetail,
  MessageItem,
} from "@/types/models";

const REACTION_PALETTE = ["👍", "❤️", "🎉", "🚀", "👀", "✅"];

function renderFormattedContent(content: string): React.ReactNode {
  const urlRegex = /(https?:\/\/[^\s]+)/g;
  const parts = content.split(urlRegex);
  return parts.map((part, idx) => {
    if (part.startsWith("http://") || part.startsWith("https://")) {
      return (
        <a
          key={idx}
          href={part}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-brand underline break-all"
        >
          {part}
        </a>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export function ChatThreadPanel({
  sendTyping,
  ackMessageRead,
}: {
  sendTyping: (conversationId: string, isTyping: boolean) => void;
  ackMessageRead: (conversationId: string, messageId: string) => void;
}) {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const selectedConversationId = useWorkspaceStore(
    (s) => s.selectedConversationId
  );
  const setMobileView = useWorkspaceStore((s) => s.setMobileView);
  const typingByConversation = useWorkspaceStore((s) => s.typingByConversation);
  const onlineUserIds = useWorkspaceStore((s) => s.onlineUserIds);
  const setActiveCall = useWorkspaceStore((s) => s.setActiveCall);

  const [replyTo, setReplyTo] = useState<MessageItem | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState("");
  const [reactionTargetId, setReactionTargetId] = useState<string | null>(null);

  // Search & filter state inside chat
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [attachmentFilter, setAttachmentFilter] = useState("");
  const [pinnedOnly, setPinnedOnly] = useState(false);
  const [starredOnly, setStarredOnly] = useState(false);
  const [limit, setLimit] = useState(50);

  // Modals: Forward, Report, Group Management, Poll Creator, Location Share, Thread Comments
  const [forwardMessageItem, setForwardMessageItem] =
    useState<MessageItem | null>(null);
  const [reportMessageItem, setReportMessageItem] =
    useState<MessageItem | null>(null);
  const [reportReason, setReportReason] = useState("Inappropriate content");
  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [pollModalOpen, setPollModalOpen] = useState(false);
  const [locationModalOpen, setLocationModalOpen] = useState(false);
  const [threadParent, setThreadParent] = useState<MessageItem | null>(null);
  const [threadReplyText, setThreadReplyText] = useState("");

  // Poll form
  const [pollQuestion, setPollQuestion] = useState("");
  const [pollOptions, setPollOptions] = useState(["", ""]);
  const [pollMultiple, setPollMultiple] = useState(false);
  const [pollAnonymous, setPollAnonymous] = useState(false);

  // Location share form
  const [locLabel, setLocLabel] = useState("Bengaluru HQ Campus");
  const [locDurationMins, setLocDurationMins] = useState(30);
  const [locIsLive, setLocIsLive] = useState(true);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const allConvsQuery = useQuery({
    queryKey: ["conversations", "lookup"],
    queryFn: () => apiFetch<ConversationSummary[]>("/api/conversations"),
  });

  const activeConv =
    (allConvsQuery.data ?? []).find((c) => c.id === selectedConversationId) ??
    null;

  const messagesQuery = useQuery({
    queryKey: [
      "messages",
      selectedConversationId,
      searchQuery,
      attachmentFilter,
      pinnedOnly,
      starredOnly,
      limit,
    ],
    queryFn: () => {
      const p = new URLSearchParams();
      p.set("conversation_id", selectedConversationId!);
      p.set("limit", String(limit));
      if (searchQuery.trim()) p.set("q", searchQuery.trim());
      if (attachmentFilter) p.set("attachment_kind", attachmentFilter);
      if (pinnedOnly) p.set("pinned_only", "true");
      if (starredOnly) p.set("starred_only", "true");
      return apiFetch<{ items: MessageItem[]; has_more: boolean }>(
        `/api/messages?${p.toString()}`
      );
    },
    enabled: Boolean(selectedConversationId),
  });

  const groupDetailQuery = useQuery({
    queryKey: ["group-detail", activeConv?.group_id],
    queryFn: () =>
      apiFetch<GroupDetail>(`/api/groups/${activeConv!.group_id!}`),
    enabled: Boolean(activeConv?.group_id && groupModalOpen),
  });

  const groupMediaQuery = useQuery({
    queryKey: ["group-media", activeConv?.group_id],
    queryFn: () =>
      apiFetch<FileLibraryItem[]>(`/api/groups/${activeConv!.group_id!}/media`),
    enabled: Boolean(activeConv?.group_id && groupModalOpen),
  });

  const employeesQuery = useQuery({
    queryKey: ["employees-add-group"],
    queryFn: () =>
      apiFetch<{ items: EmployeeProfile[] }>("/api/employees?limit=100"),
    enabled: groupModalOpen,
  });

  const threadRepliesQuery = useQuery({
    queryKey: ["thread-replies", selectedConversationId, threadParent?.id],
    queryFn: () =>
      apiFetch<{ items: MessageItem[] }>(
        `/api/messages?conversation_id=${selectedConversationId}&thread_parent_id=${threadParent!.id}`
      ),
    enabled: Boolean(selectedConversationId && threadParent),
  });

  // Mark latest message read automatically when viewing conversation
  const messages = messagesQuery.data?.items ?? [];
  const lastMsg = messages[messages.length - 1];
  useEffect(() => {
    if (!selectedConversationId || !lastMsg) return;
    if (lastMsg.sender_id !== user?.id) {
      ackMessageRead(selectedConversationId, lastMsg.id);
      apiFetch(`/api/conversations/${selectedConversationId}/read`, {
        method: "POST",
      })
        .then(() =>
          queryClient.invalidateQueries({ queryKey: ["conversations"] })
        )
        .catch(() => {});
    }
  }, [ackMessageRead, lastMsg, queryClient, selectedConversationId, user?.id]);

  if (!selectedConversationId) {
    return (
      <div className="hidden flex-1 items-center justify-center bg-canvas md:flex">
        <EmptyState
          icon={<MessageSquare className="h-6 w-6" />}
          title="Select a conversation"
          description="Choose a direct chat, group, or company channel from the middle panel to start collaborating."
        />
      </div>
    );
  }

  const refreshMessages = async () => {
    await queryClient.invalidateQueries({
      queryKey: ["messages", selectedConversationId],
    });
    await queryClient.invalidateQueries({ queryKey: ["conversations"] });
  };

  const togglePref = async (
    field: "is_pinned" | "is_archived" | "is_muted",
    val: boolean
  ) => {
    await apiFetch(
      `/api/conversations/${selectedConversationId}/preferences`,
      {
        method: "PATCH",
        body: JSON.stringify({ [field]: val }),
      }
    );
    await queryClient.invalidateQueries({ queryKey: ["conversations"] });
  };

  const clearHistory = async () => {
    try {
      await apiFetch(`/api/conversations/${selectedConversationId}/clear`, {
        method: "POST",
      });
      await refreshMessages();
      setActionBanner("Conversation history cleared for your view.");
    } catch (err) {
      setActionBanner(
        err instanceof ApiError ? err.detail : "Unable to clear history."
      );
    }
  };

  const blockPeer = async () => {
    if (!activeConv?.peer_user_id) return;
    try {
      await apiFetch(`/api/users/me/blocks/${activeConv.peer_user_id}`, {
        method: "POST",
      });
      setActionBanner("User blocked according to company communication policy.");
    } catch (err) {
      setActionBanner(
        err instanceof ApiError ? err.detail : "Cannot block this account."
      );
    }
  };

  const startCall = async (callType: "audio" | "video") => {
    try {
      const res = await apiFetch<{
        call: { id: string; livekit_room: string };
        token: string;
        livekit_ws_url: string;
      }>("/api/calls/start", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: selectedConversationId,
          call_type: callType,
        }),
      });
      setActiveCall({
        callId: res.call.id,
        title: activeConv?.title ?? "Call",
        roomName: res.call.livekit_room,
        token: res.token,
        livekitUrl: res.livekit_ws_url,
        callType,
        isMeeting: false,
      });
    } catch (err) {
      setActionBanner(
        err instanceof ApiError ? err.detail : "Unable to start call."
      );
    }
  };

  const handleSaveEdit = async (msgId: string) => {
    if (!editingText.trim()) return;
    await apiFetch(`/api/messages/${msgId}`, {
      method: "PATCH",
      body: JSON.stringify({ content: editingText }),
    });
    setEditingId(null);
    await refreshMessages();
  };

  const handleDeleteMsg = async (msgId: string) => {
    await apiFetch(`/api/messages/${msgId}`, { method: "DELETE" });
    await refreshMessages();
  };

  const handleToggleReaction = async (msgId: string, emoji: string) => {
    await apiFetch(`/api/messages/${msgId}/reactions`, {
      method: "POST",
      body: JSON.stringify({ emoji }),
    });
    setReactionTargetId(null);
    await refreshMessages();
  };

  const handleTogglePin = async (m: MessageItem) => {
    await apiFetch(`/api/messages/${m.id}/pin`, {
      method: m.is_pinned ? "DELETE" : "POST",
    });
    await refreshMessages();
  };

  const handleToggleStar = async (m: MessageItem) => {
    await apiFetch(`/api/messages/${m.id}/star`, {
      method: m.is_starred ? "DELETE" : "POST",
    });
    await refreshMessages();
  };

  const handleSaveToPocket = async (m: MessageItem) => {
    try {
      await apiFetch("/api/pocket", {
        method: "POST",
        body: JSON.stringify({
          item_type: "saved_message",
          folder: "Saved Messages",
          tags: ["chat"],
          title: `Message from ${m.sender_name}`,
          content: m.content,
          source_message_id: m.id,
        }),
      });
      setActionBanner("Saved message to your private Pocket.");
    } catch (err) {
      setActionBanner(
        err instanceof ApiError ? err.detail : "Could not save to Pocket."
      );
    }
  };

  const handleForwardTo = async (targetConvId: string) => {
    if (!forwardMessageItem) return;
    await apiFetch(`/api/messages/${forwardMessageItem.id}/forward`, {
      method: "POST",
      body: JSON.stringify({ target_conversation_id: targetConvId }),
    });
    setForwardMessageItem(null);
    setActionBanner("Message forwarded.");
  };

  const handleReportSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reportMessageItem) return;
    await apiFetch(`/api/messages/${reportMessageItem.id}/report`, {
      method: "POST",
      body: JSON.stringify({ reason: reportReason }),
    });
    setReportMessageItem(null);
    setActionBanner("Message reported to administrators for moderation.");
  };

  const handleCreatePoll = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanOptions = pollOptions.map((o) => o.trim()).filter(Boolean);
    if (cleanOptions.length < 2) return;
    await apiFetch("/api/polls", {
      method: "POST",
      body: JSON.stringify({
        conversation_id: selectedConversationId,
        question: pollQuestion,
        options: cleanOptions,
        is_multiple_choice: pollMultiple,
        is_anonymous: pollAnonymous,
      }),
    });
    setPollQuestion("");
    setPollOptions(["", ""]);
    setPollModalOpen(false);
    await refreshMessages();
  };

  const handleVotePoll = async (pollId: string, optionId: string) => {
    await apiFetch(`/api/polls/${pollId}/vote`, {
      method: "POST",
      body: JSON.stringify({ option_ids: [optionId] }),
    });
    await refreshMessages();
  };

  const handleShareLocation = async (e: React.FormEvent) => {
    e.preventDefault();
    let lat = 12.9716;
    let lng = 77.5946;
    if (typeof navigator !== "undefined" && navigator.geolocation) {
      try {
        const pos = await new Promise<GeolocationPosition>(
          (resolve, reject) =>
            navigator.geolocation.getCurrentPosition(resolve, reject, {
              timeout: 2500,
            })
        );
        lat = pos.coords.latitude;
        lng = pos.coords.longitude;
      } catch {
        // Use campus coordinates if geolocation permission declined in headless sandbox
      }
    }
    await apiFetch("/api/location/share", {
      method: "POST",
      body: JSON.stringify({
        conversation_id: selectedConversationId,
        latitude: lat,
        longitude: lng,
        label: locLabel,
        is_live: locIsLive,
        duration_minutes: locDurationMins,
      }),
    });
    setLocationModalOpen(false);
    await refreshMessages();
  };

  const handleStopLocationShare = async (shareId: string) => {
    await apiFetch(`/api/location/${shareId}/stop`, { method: "POST" });
    await refreshMessages();
  };

  const handleSendThreadComment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!threadParent || !threadReplyText.trim()) return;
    await apiFetch("/api/messages", {
      method: "POST",
      body: JSON.stringify({
        conversation_id: selectedConversationId,
        content: threadReplyText,
        thread_parent_id: threadParent.id,
      }),
    });
    setThreadReplyText("");
    await queryClient.invalidateQueries({
      queryKey: ["thread-replies", selectedConversationId, threadParent.id],
    });
    await refreshMessages();
  };

  const typingMap = typingByConversation[selectedConversationId] ?? {};
  const typingNames = Object.entries(typingMap)
    .filter(([uid]) => uid !== user?.id)
    .map(([, name]) => name);

  const peerLiveOnline = activeConv?.peer_user_id
    ? Boolean(onlineUserIds[activeConv.peer_user_id]) || activeConv.peer_online
    : undefined;

  const isAnnouncementRestricted =
    activeConv?.type === "channel" &&
    activeConv.is_announcement_only &&
    !user?.roles.some((r) =>
      ["super_admin", "hr_admin", "department_admin"].includes(r)
    );

  return (
    <section
      aria-label="Active conversation"
      className="flex h-full flex-1 flex-col bg-canvas pb-14 md:pb-0"
    >
      {/* Conversation Header */}
      <header className="flex items-center justify-between gap-3 border-b border-line bg-surface px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => setMobileView("list")}
            aria-label="Back to conversation list"
            className="rounded-lg p-1.5 text-muted hover:bg-elevated md:hidden"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>

          <UserAvatar
            name={activeConv?.title ?? "Conversation"}
            avatarUrl={activeConv?.avatar_url}
            isOnline={
              activeConv?.type === "direct" ? peerLiveOnline : undefined
            }
            size="md"
          />

          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="truncate text-sm font-semibold text-ink">
                {activeConv?.title ?? "Conversation"}
              </h2>
              {activeConv?.is_announcement_only ? (
                <Badge tone="brand">Official Channel</Badge>
              ) : null}
            </div>
            <p className="truncate text-[11px] text-muted">
              {activeConv?.type === "direct"
                ? peerLiveOnline
                  ? `Online · ${activeConv.subtitle ?? "Sagittariuz"}`
                  : activeConv.subtitle ?? "Offline"
                : `${activeConv?.member_count ?? 1} members · ${
                    activeConv?.subtitle ?? ""
                  }`}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1">
          {activeConv?.type !== "channel" ? (
            <>
              <Button
                variant="ghost"
                size="icon"
                title="Start audio call"
                aria-label="Start audio call"
                onClick={() => void startCall("audio")}
              >
                <Phone className="h-4 w-4" />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                title="Start video call"
                aria-label="Start video call"
                onClick={() => void startCall("video")}
              >
                <Video className="h-4 w-4" />
              </Button>
            </>
          ) : null}

          <Button
            variant={searchOpen ? "secondary" : "ghost"}
            size="icon"
            title="Search in conversation"
            aria-label="Search in conversation"
            onClick={() => setSearchOpen((prev) => !prev)}
          >
            <Search className="h-4 w-4" />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            title={activeConv?.is_pinned ? "Unpin chat" : "Pin chat"}
            aria-label="Toggle pin conversation"
            onClick={() =>
              void togglePref("is_pinned", !activeConv?.is_pinned)
            }
          >
            <Pin
              className={cn(
                "h-4 w-4",
                activeConv?.is_pinned && "text-brand"
              )}
            />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            title={activeConv?.is_muted ? "Unmute" : "Mute notifications"}
            aria-label="Toggle mute conversation"
            onClick={() => void togglePref("is_muted", !activeConv?.is_muted)}
          >
            <BellOff
              className={cn(
                "h-4 w-4",
                activeConv?.is_muted && "text-warning"
              )}
            />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            title={activeConv?.is_archived ? "Unarchive" : "Archive chat"}
            aria-label="Toggle archive conversation"
            onClick={() =>
              void togglePref("is_archived", !activeConv?.is_archived)
            }
          >
            <Archive className="h-4 w-4" />
          </Button>

          {activeConv?.type === "group" ? (
            <Button
              id="open-group-settings-btn"
              variant="ghost"
              size="icon"
              title="Group members & permissions"
              aria-label="Group members and permissions"
              onClick={() => setGroupModalOpen(true)}
            >
              <Settings2 className="h-4 w-4" />
            </Button>
          ) : null}

          {activeConv?.type === "direct" ? (
            <Button
              variant="ghost"
              size="icon"
              title="Block user"
              aria-label="Block user"
              onClick={() => void blockPeer()}
            >
              <ShieldBan className="h-4 w-4" />
            </Button>
          ) : null}

          <Button
            variant="ghost"
            size="sm"
            title="Clear chat history"
            onClick={() => void clearHistory()}
            className="hidden lg:inline-flex"
          >
            Clear
          </Button>
        </div>
      </header>

      {actionBanner ? (
        <div className="flex items-center justify-between border-b border-brand/25 bg-brand/10 px-4 py-1.5 text-xs text-ink">
          <span>{actionBanner}</span>
          <button
            type="button"
            onClick={() => setActionBanner(null)}
            className="text-xs font-semibold text-brand"
          >
            Dismiss
          </button>
        </div>
      ) : null}

      {/* Advanced In-Chat Search & Filters Bar */}
      {searchOpen ? (
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-elevated/60 px-4 py-2.5 text-xs">
          <Input
            placeholder="Search messages..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="h-8 max-w-xs text-xs"
          />
          <select
            value={attachmentFilter}
            onChange={(e) => setAttachmentFilter(e.target.value)}
            aria-label="Filter by attachment type"
            className="h-8 rounded-lg border border-line-strong bg-surface px-2 text-xs text-ink"
          >
            <option value="">All types</option>
            <option value="image">Images</option>
            <option value="video">Videos</option>
            <option value="pdf">PDFs</option>
            <option value="document">Documents</option>
            <option value="voice">Voice notes</option>
          </select>
          <button
            type="button"
            onClick={() => setPinnedOnly((p) => !p)}
            className={cn(
              "rounded-lg border px-2.5 py-1",
              pinnedOnly
                ? "border-brand bg-brand text-white"
                : "border-line bg-surface text-ink"
            )}
          >
            Pinned
          </button>
          <button
            type="button"
            onClick={() => setStarredOnly((s) => !s)}
            className={cn(
              "rounded-lg border px-2.5 py-1",
              starredOnly
                ? "border-brand bg-brand text-white"
                : "border-line bg-surface text-ink"
            )}
          >
            Starred
          </button>
        </div>
      ) : null}

      {/* Message History Stream */}
      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {messagesQuery.data?.has_more ? (
          <div className="flex justify-center">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setLimit((prev) => prev + 50)}
            >
              Load earlier messages
            </Button>
          </div>
        ) : null}

        {messages.length === 0 ? (
          <EmptyState
            icon={<MessageSquare className="h-5 w-5" />}
            title="No messages yet"
            description="Send the first message, share a document, or start a voice note below."
          />
        ) : (
          messages.map((m) => {
            const isMine = m.sender_id === user?.id;
            const isDeleted = m.deleted_at !== null;

            return (
              <article
                key={m.id}
                className={cn(
                  "group relative flex gap-3",
                  isMine ? "flex-row-reverse" : "flex-row"
                )}
              >
                <UserAvatar
                  name={m.sender_name}
                  avatarUrl={m.sender_avatar}
                  size="sm"
                />

                <div
                  className={cn(
                    "max-w-[78%] rounded-2xl border px-3.5 py-2.5 shadow-2xs",
                    isMine
                      ? "border-brand/30 bg-brand/10 text-ink"
                      : "border-line bg-surface text-ink"
                  )}
                >
                  <div className="mb-1 flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="font-semibold text-ink">
                      {m.sender_name}
                    </span>
                    <span className="text-muted">
                      {formatRelativeTime(m.created_at)}
                    </span>
                    {m.edited_at ? (
                      <span className="text-muted italic">(edited)</span>
                    ) : null}
                    {m.forwarded_from_id ? (
                      <Badge tone="neutral">Forwarded</Badge>
                    ) : null}
                    {m.is_pinned ? <Badge tone="brand">Pinned</Badge> : null}
                    {m.is_starred ? (
                      <Star className="h-3 w-3 fill-warning text-warning" />
                    ) : null}
                  </div>

                  {m.reply_preview ? (
                    <div className="mb-2 rounded-lg border-l-2 border-brand bg-elevated/80 px-2.5 py-1 text-[11px]">
                      <div className="font-semibold text-brand">
                        {m.reply_preview.sender_name}
                      </div>
                      <div className="truncate text-muted">
                        {m.reply_preview.content}
                      </div>
                    </div>
                  ) : null}

                  {editingId === m.id ? (
                    <div className="space-y-2">
                      <Input
                        value={editingText}
                        onChange={(e) => setEditingText(e.target.value)}
                      />
                      <div className="flex gap-1.5">
                        <Button
                          size="sm"
                          onClick={() => void handleSaveEdit(m.id)}
                        >
                          Save
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setEditingId(null)}
                        >
                          Cancel
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <p
                      className={cn(
                        "whitespace-pre-wrap text-sm leading-relaxed break-words",
                        isDeleted && "text-muted italic"
                      )}
                    >
                      {renderFormattedContent(m.content)}
                    </p>
                  )}

                  {/* Attachments (Image / Video / Voice / PDF / Document) */}
                  {m.attachments.length > 0 ? (
                    <div className="mt-2.5 space-y-2">
                      {m.attachments.map((att) => {
                        if (att.attachment_kind === "image") {
                          return (
                            <div key={att.id} className="overflow-hidden rounded-xl border border-line">
                              {/* eslint-disable-next-line @next/next/no-img-element */}
                              <img
                                src={att.preview_url}
                                alt={att.original_name}
                                className="max-h-64 w-auto object-contain"
                              />
                              <div className="flex items-center justify-between bg-elevated px-3 py-1.5 text-[11px]">
                                <span className="truncate">{att.original_name}</span>
                                <a
                                  href={att.download_url}
                                  className="font-semibold text-brand hover:underline"
                                >
                                  Download ({formatBytes(att.size_bytes)})
                                </a>
                              </div>
                            </div>
                          );
                        }
                        if (att.attachment_kind === "video") {
                          return (
                            <video
                              key={att.id}
                              controls
                              src={att.preview_url}
                              className="max-h-64 rounded-xl border border-line"
                            />
                          );
                        }
                        if (
                          att.attachment_kind === "voice" ||
                          att.attachment_kind === "audio"
                        ) {
                          return (
                            <div
                              key={att.id}
                              className="rounded-xl border border-line bg-elevated p-2.5"
                            >
                              <div className="mb-1 text-[11px] font-medium text-muted">
                                Voice message{" "}
                                {att.duration_seconds
                                  ? `(${att.duration_seconds}s)`
                                  : ""}
                              </div>
                              <audio
                                controls
                                src={att.preview_url}
                                className="h-8 w-full max-w-xs"
                              />
                            </div>
                          );
                        }
                        return (
                          <a
                            key={att.id}
                            href={att.download_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="flex items-center justify-between gap-3 rounded-xl border border-line bg-elevated px-3 py-2 text-xs hover:border-brand"
                          >
                            <div className="flex min-w-0 items-center gap-2">
                              <FileText className="h-4 w-4 shrink-0 text-brand" />
                              <div className="min-w-0">
                                <div className="truncate font-medium text-ink">
                                  {att.original_name}
                                </div>
                                <div className="text-[10px] uppercase text-muted">
                                  {att.extension} · {formatBytes(att.size_bytes)}
                                </div>
                              </div>
                            </div>
                            <Download className="h-4 w-4 shrink-0 text-brand" />
                          </a>
                        );
                      })}
                    </div>
                  ) : null}

                  {/* Embedded Poll Card with Visual Bar Chart */}
                  {m.poll ? (
                    <div className="mt-3 rounded-xl border border-line bg-elevated/70 p-3.5">
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-ink">
                          {m.poll.question}
                        </span>
                        <Badge tone={m.poll.is_closed ? "neutral" : "brand"}>
                          {m.poll.is_closed ? "Closed" : "Active Poll"}
                        </Badge>
                      </div>
                      <div className="mb-2.5 text-[11px] text-muted">
                        {m.poll.total_votes} votes ·{" "}
                        {m.poll.is_multiple_choice
                          ? "Multiple choice"
                          : "Single choice"}
                        {m.poll.is_anonymous ? " · Anonymous" : ""}
                      </div>
                      <div className="space-y-2">
                        {m.poll.options.map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            disabled={m.poll!.is_closed}
                            onClick={() =>
                              void handleVotePoll(m.poll!.id, opt.id)
                            }
                            className={cn(
                              "w-full rounded-lg border p-2 text-left text-xs transition",
                              opt.voted_by_me
                                ? "border-brand bg-brand/10"
                                : "border-line bg-surface hover:border-brand/50"
                            )}
                          >
                            <div className="mb-1 flex justify-between font-medium">
                              <span>{opt.option_text}</span>
                              <span>
                                {opt.vote_count} ({opt.percentage}%)
                              </span>
                            </div>
                            <div className="h-2 w-full overflow-hidden rounded-full bg-elevated">
                              <div
                                className="h-full bg-brand transition-all"
                                style={{ width: `${opt.percentage}%` }}
                              />
                            </div>
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {/* Embedded Live Location Card */}
                  {m.location ? (
                    <div className="mt-3 rounded-xl border border-line bg-elevated/70 p-3">
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                          <MapPin className="h-4 w-4 text-brand" />
                          <span>
                            {m.location.label ?? "Shared Location"}
                          </span>
                        </div>
                        <Badge
                          tone={m.location.is_active ? "success" : "neutral"}
                        >
                          {m.location.is_active ? "Live" : "Expired"}
                        </Badge>
                      </div>
                      <p className="mt-1 font-mono text-[11px] text-muted">
                        Lat {m.location.latitude.toFixed(4)}, Lng{" "}
                        {m.location.longitude.toFixed(4)}
                      </p>
                      <div className="mt-2 overflow-hidden rounded-lg border border-line">
                        <iframe
                          title={`Location map ${m.location.id}`}
                          src={`https://www.openstreetmap.org/export/embed.html?bbox=${
                            m.location.longitude - 0.01
                          }%2C${m.location.latitude - 0.01}%2C${
                            m.location.longitude + 0.01
                          }%2C${
                            m.location.latitude + 0.01
                          }&layer=mapnik&marker=${m.location.latitude}%2C${
                            m.location.longitude
                          }`}
                          className="h-36 w-full"
                          loading="lazy"
                        />
                      </div>
                      {m.location.is_active &&
                      m.location.user_id === user?.id ? (
                        <Button
                          size="sm"
                          variant="danger"
                          className="mt-2"
                          onClick={() =>
                            void handleStopLocationShare(m.location!.id)
                          }
                        >
                          Stop Sharing Location
                        </Button>
                      ) : null}
                    </div>
                  ) : null}

                  {/* Reaction Badges */}
                  {m.reactions.length > 0 ? (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {m.reactions.map((rx) => (
                        <button
                          key={rx.emoji}
                          type="button"
                          onClick={() =>
                            void handleToggleReaction(m.id, rx.emoji)
                          }
                          className={cn(
                            "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs",
                            rx.reacted_by_me
                              ? "border-brand bg-brand/15 text-brand"
                              : "border-line bg-elevated text-ink"
                          )}
                        >
                          <span>{rx.emoji}</span>
                          <span>{rx.count}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}

                  {/* Delivery Receipt & Channel Comments Count */}
                  <div className="mt-1.5 flex items-center justify-between gap-3 text-[10px] text-muted">
                    {activeConv?.type === "channel" && !isDeleted ? (
                      <button
                        type="button"
                        onClick={() => setThreadParent(m)}
                        className="inline-flex items-center gap-1 font-medium text-brand hover:underline"
                      >
                        <MessageCircle className="h-3 w-3" />
                        <span>
                          {m.thread_reply_count > 0
                            ? `${m.thread_reply_count} comments`
                            : "Comment"}
                        </span>
                      </button>
                    ) : (
                      <span />
                    )}

                    {isMine ? (
                      <span className="inline-flex items-center gap-1">
                        {m.delivery_status === "read" ? (
                          <>
                            <CheckCheck className="h-3.5 w-3.5 text-brand" />
                            <span>Read</span>
                          </>
                        ) : m.delivery_status === "delivered" ? (
                          <>
                            <CheckCheck className="h-3.5 w-3.5" />
                            <span>Delivered</span>
                          </>
                        ) : (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            <span>Sent</span>
                          </>
                        )}
                      </span>
                    ) : null}
                  </div>

                  {/* Message Action Toolbar */}
                  {!isDeleted ? (
                    <div className="mt-2 flex flex-wrap items-center gap-1 border-t border-line/60 pt-1.5 opacity-90 transition group-hover:opacity-100">
                      <button
                        type="button"
                        title="Reply"
                        onClick={() => setReplyTo(m)}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <Reply className="h-3.5 w-3.5" />
                      </button>

                      <div className="relative">
                        <button
                          type="button"
                          title="React"
                          onClick={() =>
                            setReactionTargetId((cur) =>
                              cur === m.id ? null : m.id
                            )
                          }
                          className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                        >
                          <SmilePlus className="h-3.5 w-3.5" />
                        </button>
                        {reactionTargetId === m.id ? (
                          <div className="absolute bottom-7 left-0 z-10 flex gap-1 rounded-full border border-line bg-surface px-2 py-1 shadow-lg">
                            {REACTION_PALETTE.map((em) => (
                              <button
                                key={em}
                                type="button"
                                onClick={() =>
                                  void handleToggleReaction(m.id, em)
                                }
                                className="text-sm hover:scale-110"
                              >
                                {em}
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>

                      <button
                        type="button"
                        title="Forward"
                        onClick={() => setForwardMessageItem(m)}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <CornerUpRight className="h-3.5 w-3.5" />
                      </button>

                      <button
                        type="button"
                        title={m.is_pinned ? "Unpin" : "Pin"}
                        onClick={() => void handleTogglePin(m)}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <Pin className="h-3.5 w-3.5" />
                      </button>

                      <button
                        type="button"
                        title={m.is_starred ? "Unstar" : "Star"}
                        onClick={() => void handleToggleStar(m)}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <Star className="h-3.5 w-3.5" />
                      </button>

                      <button
                        type="button"
                        title="Save to Pocket"
                        onClick={() => void handleSaveToPocket(m)}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <BookmarkPlus className="h-3.5 w-3.5" />
                      </button>

                      <button
                        type="button"
                        title="Copy message"
                        onClick={() => {
                          void navigator.clipboard?.writeText(m.content);
                          setActionBanner("Copied message text.");
                        }}
                        className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </button>

                      {isMine ? (
                        <button
                          type="button"
                          title="Edit"
                          onClick={() => {
                            setEditingId(m.id);
                            setEditingText(m.content);
                          }}
                          className="rounded p-1 text-muted hover:bg-elevated hover:text-ink"
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                        </button>
                      ) : null}

                      {isMine ||
                      user?.roles.includes("super_admin") ||
                      user?.roles.includes("department_admin") ? (
                        <button
                          type="button"
                          title="Delete"
                          onClick={() => void handleDeleteMsg(m.id)}
                          className="rounded p-1 text-muted hover:bg-elevated hover:text-danger"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      ) : null}

                      {!isMine ? (
                        <button
                          type="button"
                          title="Report inappropriate message"
                          onClick={() => setReportMessageItem(m)}
                          className="rounded p-1 text-muted hover:bg-elevated hover:text-warning"
                        >
                          <Flag className="h-3.5 w-3.5" />
                        </button>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              </article>
            );
          })
        )}

        {typingNames.length > 0 ? (
          <div className="px-2 text-xs text-muted italic">
            {typingNames.join(", ")}{" "}
            {typingNames.length === 1 ? "is" : "are"} typing...
          </div>
        ) : null}
      </div>

      {/* Composer */}
      <MessageComposer
        conversationId={selectedConversationId}
        conversationType={activeConv?.type ?? "direct"}
        disabledReason={
          isAnnouncementRestricted
            ? "Only authorized company publishers can post in this announcement channel."
            : null
        }
        replyTo={replyTo}
        onClearReply={() => setReplyTo(null)}
        onMessageSent={() => void refreshMessages()}
        onTyping={(isTyping) => sendTyping(selectedConversationId, isTyping)}
        onOpenPollCreator={() => setPollModalOpen(true)}
        onOpenLocationShare={() => setLocationModalOpen(true)}
      />

      {/* Forward Message Modal */}
      <ModalDialog
        open={Boolean(forwardMessageItem)}
        onClose={() => setForwardMessageItem(null)}
        title="Forward Message"
        description="Choose a conversation to forward this message into."
      >
        <div className="max-h-72 space-y-1.5 overflow-y-auto">
          {(allConvsQuery.data ?? []).map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => void handleForwardTo(c.id)}
              className="flex w-full items-center justify-between rounded-lg border border-line px-3 py-2 text-left text-xs hover:bg-elevated"
            >
              <span className="font-medium text-ink">{c.title}</span>
              <Badge tone="brand">{c.type}</Badge>
            </button>
          ))}
        </div>
      </ModalDialog>

      {/* Report Message Modal */}
      <ModalDialog
        open={Boolean(reportMessageItem)}
        onClose={() => setReportMessageItem(null)}
        title="Report Inappropriate Message"
        description="Flag this message for review by Sagittariuz compliance moderators."
      >
        <form onSubmit={handleReportSubmit} className="space-y-3">
          <Input
            required
            value={reportReason}
            onChange={(e) => setReportReason(e.target.value)}
            placeholder="Reason for report..."
          />
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setReportMessageItem(null)}
            >
              Cancel
            </Button>
            <Button type="submit" variant="danger">
              Submit Report
            </Button>
          </div>
        </form>
      </ModalDialog>

      {/* Create Poll Modal */}
      <ModalDialog
        open={pollModalOpen}
        onClose={() => setPollModalOpen(false)}
        title="Create Group / Channel Poll"
        description="Gather instant team feedback with live result charts."
      >
        <form onSubmit={handleCreatePoll} className="space-y-3">
          <div>
            <label
              htmlFor="poll-question"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Question
            </label>
            <Input
              id="poll-question"
              required
              placeholder="What day should we schedule the company meeting?"
              value={pollQuestion}
              onChange={(e) => setPollQuestion(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <div className="text-xs font-medium text-ink">Options</div>
            {pollOptions.map((opt, idx) => (
              <Input
                key={idx}
                required={idx < 2}
                placeholder={`Option ${idx + 1}`}
                value={opt}
                onChange={(e) =>
                  setPollOptions((prev) =>
                    prev.map((item, i) => (i === idx ? e.target.value : item))
                  )
                }
              />
            ))}
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => setPollOptions((prev) => [...prev, ""])}
            >
              + Add Option
            </Button>
          </div>
          <div className="space-y-2 text-xs">
            <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2">
              <span>Allow multiple choices</span>
              <input
                type="checkbox"
                checked={pollMultiple}
                onChange={(e) => setPollMultiple(e.target.checked)}
              />
            </label>
            <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2">
              <span>Anonymous voting</span>
              <input
                type="checkbox"
                checked={pollAnonymous}
                onChange={(e) => setPollAnonymous(e.target.checked)}
              />
            </label>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setPollModalOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit">Publish Poll</Button>
          </div>
        </form>
      </ModalDialog>

      {/* Opt-In Live Location Sharing Modal */}
      <ModalDialog
        open={locationModalOpen}
        onClose={() => setLocationModalOpen(false)}
        title="Opt-In Location Sharing"
        description="Location sharing never runs in the background without your explicit consent and automatically expires."
      >
        <form onSubmit={handleShareLocation} className="space-y-3">
          <div>
            <label
              htmlFor="loc-label"
              className="mb-1 block text-xs font-medium text-ink"
            >
              Location label
            </label>
            <Input
              id="loc-label"
              value={locLabel}
              onChange={(e) => setLocLabel(e.target.value)}
            />
          </div>
          <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-xs">
            <span>Share live session for selected duration</span>
            <input
              type="checkbox"
              checked={locIsLive}
              onChange={(e) => setLocIsLive(e.target.checked)}
            />
          </label>
          {locIsLive ? (
            <div>
              <label
                htmlFor="loc-duration"
                className="mb-1 block text-xs font-medium text-ink"
              >
                Auto-expire duration
              </label>
              <select
                id="loc-duration"
                value={locDurationMins}
                onChange={(e) => setLocDurationMins(Number(e.target.value))}
                className="h-10 w-full rounded-lg border border-line-strong bg-surface px-3 text-sm text-ink"
              >
                <option value={15}>15 minutes</option>
                <option value={30}>30 minutes</option>
                <option value={60}>1 hour</option>
                <option value={240}>4 hours</option>
              </select>
            </div>
          ) : null}
          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setLocationModalOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit">Share Location Now</Button>
          </div>
        </form>
      </ModalDialog>

      {/* Channel Threaded Comments Modal */}
      <ModalDialog
        open={Boolean(threadParent)}
        onClose={() => setThreadParent(null)}
        title="Channel Post Comments"
        description={threadParent?.content.slice(0, 100)}
      >
        <div className="space-y-3">
          <div className="max-h-64 space-y-2 overflow-y-auto">
            {(threadRepliesQuery.data?.items ?? []).map((reply) => (
              <div
                key={reply.id}
                className="rounded-lg border border-line bg-elevated/60 p-2.5 text-xs"
              >
                <div className="font-semibold text-ink">
                  {reply.sender_name}{" "}
                  <span className="font-normal text-muted">
                    · {formatRelativeTime(reply.created_at)}
                  </span>
                </div>
                <p className="mt-1 text-ink">{reply.content}</p>
              </div>
            ))}
          </div>
          <form onSubmit={handleSendThreadComment} className="flex gap-2">
            <Input
              placeholder="Write a comment..."
              value={threadReplyText}
              onChange={(e) => setThreadReplyText(e.target.value)}
              required
            />
            <Button type="submit">Reply</Button>
          </form>
        </div>
      </ModalDialog>

      {/* Group Settings, Members, Permissions, Ownership & Media Modal */}
      <ModalDialog
        open={groupModalOpen}
        onClose={() => setGroupModalOpen(false)}
        title={groupDetailQuery.data?.name ?? "Group Settings"}
        description="Manage group members, administrators, permissions, media library, and ownership."
        maxWidthClass="max-w-2xl"
      >
        {groupDetailQuery.data ? (
          <div className="space-y-5 text-xs">
            {/* Permission Policy Controls */}
            <div>
              <h2 className="mb-2 font-semibold text-ink">
                Group Permission Settings
              </h2>
              <div className="grid gap-2 sm:grid-cols-2">
                {[
                  ["who_can_send_messages", "Who can send messages"],
                  ["who_can_add_members", "Who can add members"],
                  ["who_can_edit_details", "Who can edit group details"],
                  ["who_can_pin_messages", "Who can pin messages"],
                  ["who_can_create_polls", "Who can create polls"],
                  ["who_can_invite_members", "Who can invite new members"],
                ].map(([key, label]) => (
                  <label
                    key={key}
                    className="flex items-center justify-between rounded-lg border border-line p-2"
                  >
                    <span>{label}</span>
                    <select
                      disabled={
                        !["owner", "admin"].includes(
                          groupDetailQuery.data!.my_role
                        )
                      }
                      value={
                        groupDetailQuery.data!.permission_policy[key!] ??
                        "all_members"
                      }
                      onChange={async (e) => {
                        await apiFetch(
                          `/api/groups/${groupDetailQuery.data!.id}`,
                          {
                            method: "PATCH",
                            body: JSON.stringify({
                              permission_policy: {
                                [key!]: e.target.value,
                              },
                            }),
                          }
                        );
                        await groupDetailQuery.refetch();
                      }}
                      className="rounded border border-line-strong bg-surface px-2 py-1"
                    >
                      <option value="all_members">All members</option>
                      <option value="admins_only">Admins only</option>
                    </select>
                  </label>
                ))}
              </div>
            </div>

            {/* Members & Roles */}
            <div>
              <h2 className="mb-2 font-semibold text-ink">
                Group Members ({groupDetailQuery.data.members.length})
              </h2>
              <div className="max-h-48 space-y-1.5 overflow-y-auto">
                {groupDetailQuery.data.members.map((mem) => (
                  <div
                    key={mem.user_id}
                    className="flex items-center justify-between rounded-lg border border-line px-3 py-2"
                  >
                    <div className="flex items-center gap-2">
                      <UserAvatar
                        name={mem.full_name}
                        avatarUrl={mem.avatar_url}
                        isOnline={mem.is_online}
                        size="sm"
                      />
                      <div>
                        <div className="font-medium text-ink">
                          {mem.full_name}
                        </div>
                        <div className="text-[11px] text-muted">
                          {mem.designation}
                        </div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Badge
                        tone={
                          mem.member_role === "owner"
                            ? "brand"
                            : mem.member_role === "admin"
                            ? "success"
                            : "neutral"
                        }
                      >
                        {mem.member_role}
                      </Badge>
                      {groupDetailQuery.data!.my_role === "owner" &&
                      mem.user_id !== user?.id ? (
                        <>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={async () => {
                              await apiFetch(
                                `/api/groups/${groupDetailQuery.data!.id}/members/${mem.user_id}`,
                                {
                                  method: "PATCH",
                                  body: JSON.stringify({
                                    member_role:
                                      mem.member_role === "admin"
                                        ? "member"
                                        : "admin",
                                  }),
                                }
                              );
                              await groupDetailQuery.refetch();
                            }}
                          >
                            {mem.member_role === "admin"
                              ? "Demote"
                              : "Make Admin"}
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={async () => {
                              await apiFetch(
                                `/api/groups/${groupDetailQuery.data!.id}/transfer-ownership`,
                                {
                                  method: "POST",
                                  body: JSON.stringify({
                                    new_owner_id: mem.user_id,
                                  }),
                                }
                              );
                              await groupDetailQuery.refetch();
                            }}
                          >
                            Make Owner
                          </Button>
                        </>
                      ) : null}
                      {["owner", "admin"].includes(
                        groupDetailQuery.data!.my_role
                      ) &&
                      mem.member_role !== "owner" &&
                      mem.user_id !== user?.id ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await apiFetch(
                              `/api/groups/${groupDetailQuery.data!.id}/members/${mem.user_id}`,
                              { method: "DELETE" }
                            );
                            await groupDetailQuery.refetch();
                          }}
                        >
                          Remove
                        </Button>
                      ) : null}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Add Colleague */}
            <div>
              <h2 className="mb-1.5 font-semibold text-ink">Add Colleague</h2>
              <div className="flex flex-wrap gap-1.5">
                {(employeesQuery.data?.items ?? [])
                  .filter(
                    (emp) =>
                      !groupDetailQuery.data!.members.some(
                        (m) => m.user_id === emp.user_id
                      )
                  )
                  .slice(0, 6)
                  .map((emp) => (
                    <Button
                      key={emp.user_id}
                      size="sm"
                      variant="outline"
                      onClick={async () => {
                        await apiFetch(
                          `/api/groups/${groupDetailQuery.data!.id}/members`,
                          {
                            method: "POST",
                            body: JSON.stringify({ user_ids: [emp.user_id] }),
                          }
                        );
                        await groupDetailQuery.refetch();
                      }}
                    >
                      + {emp.full_name}
                    </Button>
                  ))}
              </div>
            </div>

            {/* Group Media Library */}
            <div>
              <h2 className="mb-1.5 font-semibold text-ink">
                Group Media & Files ({(groupMediaQuery.data ?? []).length})
              </h2>
              <div className="max-h-32 space-y-1 overflow-y-auto">
                {(groupMediaQuery.data ?? []).map((f) => (
                  <a
                    key={f.id}
                    href={f.download_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="flex items-center justify-between rounded-lg border border-line px-2.5 py-1.5 hover:bg-elevated"
                  >
                    <span className="truncate">{f.original_name}</span>
                    <span className="text-muted">
                      {formatBytes(f.size_bytes)}
                    </span>
                  </a>
                ))}
              </div>
            </div>

            {groupDetailQuery.data.my_role !== "owner" ? (
              <div className="flex justify-end border-t border-line pt-3">
                <Button
                  variant="danger"
                  size="sm"
                  onClick={async () => {
                    await apiFetch(
                      `/api/groups/${groupDetailQuery.data!.id}/leave`,
                      { method: "POST" }
                    );
                    setGroupModalOpen(false);
                    await queryClient.invalidateQueries({
                      queryKey: ["conversations"],
                    });
                  }}
                >
                  Leave Group
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}
      </ModalDialog>
    </section>
  );
}
