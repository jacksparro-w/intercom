"use client";

import React, { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BellOff,
  CircleDot,
  Eye,
  Megaphone,
  Plus,
  Trash2,
  Upload,
} from "lucide-react";
import { ModalDialog } from "@/components/ui/ModalDialog";
import {
  Badge,
  Button,
  EmptyState,
  Input,
  UserAvatar,
} from "@/components/ui/Primitives";
import { ApiError, apiFetch, uploadFileWithProgress } from "@/lib/api";
import { formatRelativeTime } from "@/lib/utils";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";
import type { FileLibraryItem, StoryItem } from "@/types/models";

const STORY_BG_MAP: Record<string, string> = {
  navy: "bg-[#0B1220] text-slate-100",
  cobalt: "bg-[#1D4ED8] text-white",
  slate: "bg-[#1E293B] text-slate-100",
  emerald: "bg-[#166534] text-white",
};

const STORY_REACTIONS = ["👍", "❤️", "🎉", "🔥", "👏", "🚀"];

export function StoriesModule() {
  const queryClient = useQueryClient();
  const user = useWorkspaceStore((s) => s.user);
  const mediaInputRef = useRef<HTMLInputElement | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [activeStory, setActiveStory] = useState<StoryItem | null>(null);
  const [includeMuted, setIncludeMuted] = useState(false);

  // Composer state
  const [mediaType, setMediaType] = useState<"text" | "image" | "video">(
    "text"
  );
  const [textContent, setTextContent] = useState("");
  const [caption, setCaption] = useState("");
  const [emojiBadge, setEmojiBadge] = useState("🚀");
  const [bgStyle, setBgStyle] = useState("navy");
  const [visibility, setVisibility] = useState("all_employees");
  const [trackViews, setTrackViews] = useState(true);
  const [isCompanyUpdate, setIsCompanyUpdate] = useState(false);
  const [uploadedFile, setUploadedFile] = useState<FileLibraryItem | null>(
    null
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canPublishCompanyUpdate = Boolean(
    user?.roles.some((r) => ["super_admin", "hr_admin"].includes(r))
  );

  const storiesQuery = useQuery({
    queryKey: ["stories", includeMuted],
    queryFn: () =>
      apiFetch<{
        company_updates: StoryItem[];
        colleague_stories: StoryItem[];
        muted_author_ids: string[];
      }>(`/api/stories?include_muted=${includeMuted}`),
  });

  const openStoryViewer = async (story: StoryItem) => {
    setActiveStory(story);
    await apiFetch(`/api/stories/${story.id}/view`, { method: "POST" });
    await queryClient.invalidateQueries({ queryKey: ["stories"] });
  };

  const handleMediaSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setError(null);
    const fd = new FormData();
    fd.append("file", f);
    fd.append("visibility_scope", "story");
    try {
      const up = await uploadFileWithProgress<FileLibraryItem>(
        "/api/files/upload",
        fd
      );
      setUploadedFile(up);
      setMediaType(up.mime_type.startsWith("video/") ? "video" : "image");
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Media upload failed.");
    }
    e.target.value = "";
  };

  const handlePublish = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await apiFetch("/api/stories", {
        method: "POST",
        body: JSON.stringify({
          media_type: mediaType,
          file_id: uploadedFile?.id ?? null,
          text_content: mediaType === "text" ? textContent : null,
          caption: caption || null,
          emoji_badge: emojiBadge || null,
          background_style: bgStyle,
          visibility,
          track_views_enabled: trackViews,
          is_company_update: isCompanyUpdate,
        }),
      });
      setTextContent("");
      setCaption("");
      setUploadedFile(null);
      setCreateOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["stories"] });
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Unable to publish story."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleReact = async (storyId: string, emoji: string) => {
    await apiFetch(`/api/stories/${storyId}/react`, {
      method: "POST",
      body: JSON.stringify({ emoji }),
    });
    await queryClient.invalidateQueries({ queryKey: ["stories"] });
  };

  const handleToggleMuteAuthor = async (authorId: string, isMuted: boolean) => {
    await apiFetch(`/api/stories/mutes/${authorId}`, {
      method: isMuted ? "DELETE" : "POST",
    });
    setActiveStory(null);
    await queryClient.invalidateQueries({ queryKey: ["stories"] });
  };

  const handleDeleteStory = async (storyId: string) => {
    await apiFetch(`/api/stories/${storyId}`, { method: "DELETE" });
    setActiveStory(null);
    await queryClient.invalidateQueries({ queryKey: ["stories"] });
  };

  const companyUpdates = storiesQuery.data?.company_updates ?? [];
  const colleagueStories = storiesQuery.data?.colleague_stories ?? [];
  const mutedAuthorIds = new Set(storiesQuery.data?.muted_author_ids ?? []);

  return (
    <div className="flex-1 overflow-y-auto bg-canvas p-6 pb-20 md:pb-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-4">
          <div>
            <h1 className="text-lg font-semibold text-ink">
              Employee Stories & Company Updates
            </h1>
            <p className="text-xs text-muted">
              24-hour status updates, team moments, and official announcements with privacy controls.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setIncludeMuted((m) => !m)}
            >
              {includeMuted ? "Hide Muted" : "Show Muted"}
            </Button>
            <Button
              id="publish-story-btn"
              onClick={() => {
                setError(null);
                setCreateOpen(true);
              }}
            >
              <Plus className="h-4 w-4" />
              <span>Publish Story</span>
            </Button>
          </div>
        </header>

        {/* Official Company Updates Section */}
        <section>
          <div className="mb-3 flex items-center gap-2">
            <Megaphone className="h-4 w-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              Official Company Updates
            </h2>
          </div>
          {companyUpdates.length === 0 ? (
            <div className="rounded-xl border border-line bg-surface p-4 text-xs text-muted">
              No active 24-hour company update stories right now.
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {companyUpdates.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => void openStoryViewer(st)}
                  className={`flex h-44 flex-col justify-between rounded-2xl p-4 text-left shadow-sm transition hover:scale-[1.01] ${
                    STORY_BG_MAP[st.background_style] ?? STORY_BG_MAP.navy
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <Badge tone="brand">Company Update</Badge>
                    <span className="text-lg">{st.emoji_badge ?? "📢"}</span>
                  </div>
                  <p className="line-clamp-3 text-sm font-medium">
                    {st.text_content ?? st.caption ?? "View update"}
                  </p>
                  <div className="flex items-center justify-between text-[11px] opacity-80">
                    <span>{st.author_name}</span>
                    <span>{formatRelativeTime(st.created_at)}</span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>

        {/* Colleague Stories */}
        <section>
          <div className="mb-3 flex items-center gap-2">
            <CircleDot className="h-4 w-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              Colleague Stories (Expires in 24h)
            </h2>
          </div>
          {colleagueStories.length === 0 ? (
            <EmptyState
              icon={<CircleDot className="h-6 w-6" />}
              title="No active colleague stories"
              description="Share what you are building, celebrating, or shipping today."
            />
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
              {colleagueStories.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => void openStoryViewer(st)}
                  className="flex flex-col justify-between rounded-2xl border border-line bg-surface p-4 text-left transition hover:border-brand"
                >
                  <div className="mb-3 flex items-center gap-2.5">
                    <div
                      className={`rounded-full p-0.5 ${
                        st.viewed_by_me ? "bg-line-strong" : "bg-brand"
                      }`}
                    >
                      <UserAvatar
                        name={st.author_name}
                        avatarUrl={st.author_avatar}
                        size="sm"
                      />
                    </div>
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold text-ink">
                        {st.author_name}
                      </div>
                      <div className="truncate text-[11px] text-muted">
                        {st.author_designation}
                      </div>
                    </div>
                  </div>

                  {st.media_type === "image" && st.media_url ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={st.media_url}
                      alt={st.caption ?? "Story"}
                      className="h-36 w-full rounded-xl object-cover"
                    />
                  ) : (
                    <div
                      className={`flex h-36 items-center justify-center rounded-xl p-3 text-center text-xs font-medium ${
                        STORY_BG_MAP[st.background_style] ??
                        STORY_BG_MAP.cobalt
                      }`}
                    >
                      <div>
                        {st.emoji_badge ? (
                          <div className="mb-1 text-xl">{st.emoji_badge}</div>
                        ) : null}
                        <p className="line-clamp-3">
                          {st.text_content ?? st.caption}
                        </p>
                      </div>
                    </div>
                  )}

                  <div className="mt-3 flex items-center justify-between text-[11px] text-muted">
                    <span>{formatRelativeTime(st.created_at)}</span>
                    <span className="inline-flex items-center gap-1">
                      <Eye className="h-3 w-3" />
                      {st.view_count}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Story Viewer Modal */}
      <ModalDialog
        open={Boolean(activeStory)}
        onClose={() => setActiveStory(null)}
        title={
          activeStory
            ? `${activeStory.author_name} · ${activeStory.author_designation}`
            : "Story"
        }
        description={
          activeStory
            ? `Expires ${new Date(activeStory.expires_at).toLocaleTimeString()}`
            : undefined
        }
      >
        {activeStory ? (
          <div className="space-y-4">
            {activeStory.media_type === "image" && activeStory.media_url ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={activeStory.media_url}
                alt={activeStory.caption ?? "Story"}
                className="max-h-96 w-full rounded-2xl object-contain"
              />
            ) : activeStory.media_type === "video" && activeStory.media_url ? (
              <video
                controls
                autoPlay
                src={activeStory.media_url}
                className="max-h-96 w-full rounded-2xl"
              />
            ) : (
              <div
                className={`flex min-h-56 flex-col items-center justify-center rounded-2xl p-6 text-center ${
                  STORY_BG_MAP[activeStory.background_style] ??
                  STORY_BG_MAP.navy
                }`}
              >
                {activeStory.emoji_badge ? (
                  <span className="mb-2 text-3xl">
                    {activeStory.emoji_badge}
                  </span>
                ) : null}
                <p className="text-base font-medium leading-relaxed">
                  {activeStory.text_content}
                </p>
              </div>
            )}

            {activeStory.caption ? (
              <p className="text-xs text-muted">{activeStory.caption}</p>
            ) : null}

            {/* Reactions */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
              <div className="flex gap-1.5">
                {STORY_REACTIONS.map((em) => (
                  <button
                    key={em}
                    type="button"
                    onClick={() => void handleReact(activeStory.id, em)}
                    className="rounded-full border border-line bg-elevated px-2.5 py-1 text-sm hover:border-brand"
                  >
                    {em}{" "}
                    {activeStory.reactions[em] ? (
                      <span className="text-xs">
                        {activeStory.reactions[em]}
                      </span>
                    ) : null}
                  </button>
                ))}
              </div>

              <div className="flex gap-1.5">
                {activeStory.author_id !== user?.id ? (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      void handleToggleMuteAuthor(
                        activeStory.author_id,
                        mutedAuthorIds.has(activeStory.author_id)
                      )
                    }
                  >
                    <BellOff className="h-3.5 w-3.5" />
                    <span>
                      {mutedAuthorIds.has(activeStory.author_id)
                        ? "Unmute"
                        : "Mute"}
                    </span>
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => void handleDeleteStory(activeStory.id)}
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>Delete</span>
                  </Button>
                )}
              </div>
            </div>

            {activeStory.author_id === user?.id &&
            activeStory.track_views_enabled ? (
              <div className="rounded-xl border border-line bg-elevated/60 p-3 text-xs">
                <div className="mb-1.5 font-semibold text-ink">
                  Viewed by ({activeStory.viewers.length})
                </div>
                {activeStory.viewers.map((vw) => (
                  <div
                    key={vw.viewer_id}
                    className="flex items-center justify-between py-0.5 text-muted"
                  >
                    <span>{vw.full_name}</span>
                    <span>{vw.reaction_emoji ?? "Viewed"}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </ModalDialog>

      {/* Publish Story Modal */}
      <ModalDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Publish 24-Hour Story"
        description="Share a status update, photo, or short video clip with colleagues."
      >
        <form onSubmit={handlePublish} className="space-y-3.5">
          {error ? (
            <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
              {error}
            </div>
          ) : null}

          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              variant={mediaType === "text" ? "primary" : "outline"}
              onClick={() => {
                setMediaType("text");
                setUploadedFile(null);
              }}
            >
              Text Story
            </Button>
            <Button
              type="button"
              size="sm"
              variant={mediaType !== "text" ? "primary" : "outline"}
              onClick={() => mediaInputRef.current?.click()}
            >
              <Upload className="h-3.5 w-3.5" />
              <span>Image / Video</span>
            </Button>
            <input
              ref={mediaInputRef}
              type="file"
              accept="image/png,image/jpeg,video/mp4"
              hidden
              onChange={handleMediaSelect}
            />
          </div>

          {mediaType === "text" ? (
            <>
              <textarea
                required
                rows={3}
                placeholder="What are you working on today?"
                value={textContent}
                onChange={(e) => setTextContent(e.target.value)}
                className="w-full rounded-xl border border-line-strong bg-surface p-3 text-sm text-ink"
              />
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">
                    Card theme
                  </label>
                  <select
                    value={bgStyle}
                    onChange={(e) => setBgStyle(e.target.value)}
                    className="h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-xs text-ink"
                  >
                    <option value="navy">Dark Navy</option>
                    <option value="cobalt">Cobalt Blue</option>
                    <option value="slate">Slate Graphite</option>
                    <option value="emerald">Emerald</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-ink">
                    Emoji badge
                  </label>
                  <Input
                    value={emojiBadge}
                    onChange={(e) => setEmojiBadge(e.target.value)}
                    className="h-9"
                  />
                </div>
              </div>
            </>
          ) : (
            <div className="rounded-xl border border-line bg-elevated p-3 text-xs">
              Selected media:{" "}
              <strong>{uploadedFile?.original_name ?? "Uploading..."}</strong>
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs font-medium text-ink">
              Caption (optional)
            </label>
            <Input
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="Add context..."
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-ink">
                Who can view
              </label>
              <select
                value={visibility}
                onChange={(e) => setVisibility(e.target.value)}
                className="h-9 w-full rounded-lg border border-line-strong bg-surface px-2.5 text-xs text-ink"
              >
                <option value="all_employees">All Sagittariuz employees</option>
                <option value="department_only">My department only</option>
              </select>
            </div>

            <label className="flex items-center justify-between rounded-lg border border-line px-3 py-2 text-xs">
              <span>Track story views</span>
              <input
                type="checkbox"
                checked={trackViews}
                onChange={(e) => setTrackViews(e.target.checked)}
              />
            </label>
          </div>

          {canPublishCompanyUpdate ? (
            <label className="flex items-center justify-between rounded-lg border border-brand/30 bg-brand/10 px-3 py-2 text-xs font-medium">
              <span>Publish in Official Company Updates section</span>
              <input
                type="checkbox"
                checked={isCompanyUpdate}
                onChange={(e) => setIsCompanyUpdate(e.target.checked)}
              />
            </label>
          ) : null}

          <div className="flex justify-end gap-2 pt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => setCreateOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" loading={submitting}>
              Publish Story
            </Button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
