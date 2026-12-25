"use client";

import React, { useRef, useState } from "react";
import {
  BarChart3,
  Bold,
  Code,
  FileUp,
  ImagePlus,
  Italic,
  MapPin,
  Mic,
  Paperclip,
  Send,
  Smile,
  Square,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/Primitives";
import { ApiError, apiFetch, uploadFileWithProgress } from "@/lib/api";
import type { FileLibraryItem, MessageItem } from "@/types/models";

const QUICK_EMOJIS = [
  "👍",
  "🎉",
  "🚀",
  "✅",
  "💡",
  "❤️",
  "👏",
  "🔥",
  "🙌",
  "👀",
  "📌",
  "🤝",
];

interface MessageComposerProps {
  conversationId: string;
  conversationType: "direct" | "group" | "channel" | "meeting";
  disabledReason?: string | null;
  replyTo: MessageItem | null;
  onClearReply: () => void;
  onMessageSent: () => void;
  onTyping: (isTyping: boolean) => void;
  onOpenPollCreator?: () => void;
  onOpenLocationShare?: () => void;
}

export function MessageComposer({
  conversationId,
  conversationType,
  disabledReason,
  replyTo,
  onClearReply,
  onMessageSent,
  onTyping,
  onOpenPollCreator,
  onOpenLocationShare,
}: MessageComposerProps) {
  const [text, setText] = useState("");
  const [emojiOpen, setEmojiOpen] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<FileLibraryItem[]>([]);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Voice recording state
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const recordIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const typingTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);

  const triggerTyping = () => {
    onTyping(true);
    if (typingTimeoutRef.current) clearTimeout(typingTimeoutRef.current);
    typingTimeoutRef.current = setTimeout(() => onTyping(false), 2200);
  };

  const applyWrapFormat = (wrapper: string) => {
    setText((prev) => `${prev}${prev ? " " : ""}${wrapper}text${wrapper}`);
  };

  const handleFileSelected = async (
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    setError(null);

    for (const f of Array.from(files)) {
      const formData = new FormData();
      formData.append("file", f);
      formData.append("conversation_id", conversationId);
      formData.append("visibility_scope", "conversation");
      try {
        setUploadProgress(1);
        const uploaded = await uploadFileWithProgress<FileLibraryItem>(
          "/api/files/upload",
          formData,
          (pct) => setUploadProgress(pct)
        );
        setPendingFiles((prev) => [...prev, uploaded]);
      } catch (err) {
        setError(
          err instanceof ApiError ? err.detail : "File upload failed."
        );
      } finally {
        setUploadProgress(null);
      }
    }
    e.target.value = "";
  };

  const startVoiceRecording = async () => {
    setError(null);
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia
    ) {
      setError("Microphone recording is not supported in this browser.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      audioChunksRef.current = [];
      recorder.ondataavailable = (evt) => {
        if (evt.data.size > 0) audioChunksRef.current.push(evt.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        if (recordIntervalRef.current) clearInterval(recordIntervalRef.current);
        const duration = Math.max(recordSeconds, 1);
        setRecording(false);
        setRecordSeconds(0);

        if (audioChunksRef.current.length === 0) return;
        const blob = new Blob(audioChunksRef.current, { type: "audio/webm" });
        const voiceFile = new File(
          [blob],
          `voice-${Date.now()}.webm`,
          { type: "audio/webm" }
        );
        const fd = new FormData();
        fd.append("file", voiceFile);
        fd.append("conversation_id", conversationId);
        fd.append("visibility_scope", "conversation");
        try {
          setSending(true);
          const uploaded = await uploadFileWithProgress<FileLibraryItem>(
            "/api/files/upload",
            fd
          );
          await apiFetch("/api/messages", {
            method: "POST",
            body: JSON.stringify({
              conversation_id: conversationId,
              message_type: "voice",
              content: "Voice message",
              attachment_file_ids: [uploaded.id],
              voice_duration_seconds: duration,
              client_msg_id: `voice-${Date.now()}`,
            }),
          });
          onMessageSent();
        } catch (err) {
          setError(
            err instanceof ApiError
              ? err.detail
              : "Unable to send voice message."
          );
        } finally {
          setSending(false);
        }
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setRecordSeconds(0);
      recordIntervalRef.current = setInterval(() => {
        setRecordSeconds((s) => s + 1);
      }, 1000);
    } catch {
      setError("Microphone permission denied.");
    }
  };

  const stopVoiceRecording = () => {
    if (
      mediaRecorderRef.current &&
      mediaRecorderRef.current.state !== "inactive"
    ) {
      mediaRecorderRef.current.stop();
    }
  };

  const handleSend = async () => {
    if (sending) return;
    const trimmed = text.trim();
    if (!trimmed && pendingFiles.length === 0) return;
    setError(null);
    setSending(true);
    onTyping(false);

    try {
      const firstFile = pendingFiles[0];
      let msgType = "text";
      if (firstFile) {
        if (firstFile.mime_type.startsWith("image/")) msgType = "image";
        else if (firstFile.mime_type.startsWith("video/")) msgType = "video";
        else msgType = "document";
      }

      await apiFetch("/api/messages", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: conversationId,
          content: trimmed,
          message_type: msgType,
          reply_to_id: replyTo?.id ?? null,
          attachment_file_ids: pendingFiles.map((f) => f.id),
          client_msg_id: `msg-${Date.now()}-${Math.random()
            .toString(36)
            .slice(2, 8)}`,
        }),
      });
      setText("");
      setPendingFiles([]);
      onClearReply();
      onMessageSent();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.detail : "Failed to send message."
      );
    } finally {
      setSending(false);
    }
  };

  if (disabledReason) {
    return (
      <div className="border-t border-line bg-elevated/60 px-4 py-3 text-center text-xs text-muted">
        {disabledReason}
      </div>
    );
  }

  return (
    <div className="border-t border-line bg-surface px-4 py-3">
      {error ? (
        <div className="mb-2 flex items-center justify-between rounded-lg border border-danger/30 bg-danger/10 px-3 py-1.5 text-xs text-danger">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)}>
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {replyTo ? (
        <div className="mb-2 flex items-center justify-between rounded-lg border-l-2 border-brand bg-elevated px-3 py-1.5 text-xs">
          <div className="min-w-0">
            <span className="font-semibold text-brand">
              Replying to {replyTo.sender_name}
            </span>
            <p className="truncate text-muted">{replyTo.content}</p>
          </div>
          <button
            type="button"
            onClick={onClearReply}
            aria-label="Cancel reply"
            className="p-1 text-muted hover:text-ink"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      ) : null}

      {uploadProgress !== null ? (
        <div className="mb-2">
          <div className="mb-1 flex justify-between text-[11px] text-muted">
            <span>Scanning & encrypting upload...</span>
            <span>{uploadProgress}%</span>
          </div>
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
            <div
              className="h-full bg-brand transition-all"
              style={{ width: `${uploadProgress}%` }}
            />
          </div>
        </div>
      ) : null}

      {pendingFiles.length > 0 ? (
        <div className="mb-2 flex flex-wrap gap-2">
          {pendingFiles.map((pf) => (
            <span
              key={pf.id}
              className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-elevated px-2.5 py-1 text-xs text-ink"
            >
              <Paperclip className="h-3 w-3 text-brand" />
              <span className="max-w-44 truncate">{pf.original_name}</span>
              <button
                type="button"
                onClick={() =>
                  setPendingFiles((prev) => prev.filter((x) => x.id !== pf.id))
                }
                className="text-muted hover:text-danger"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}
        </div>
      ) : null}

      <div className="rounded-xl border border-line-strong bg-canvas focus-within:border-brand">
        {/* Formatting & Attachment Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-1 border-b border-line px-2.5 py-1.5">
          <div className="flex items-center gap-0.5">
            <button
              type="button"
              onClick={() => applyWrapFormat("**")}
              title="Bold"
              aria-label="Bold"
              className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
            >
              <Bold className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => applyWrapFormat("*")}
              title="Italic"
              aria-label="Italic"
              className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
            >
              <Italic className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => applyWrapFormat("`")}
              title="Inline code"
              aria-label="Inline code"
              className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
            >
              <Code className="h-3.5 w-3.5" />
            </button>

            <span className="mx-1 h-4 w-px bg-line" />

            <div className="relative">
              <button
                type="button"
                onClick={() => setEmojiOpen((o) => !o)}
                title="Insert emoji"
                aria-label="Insert emoji"
                className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
              >
                <Smile className="h-3.5 w-3.5" />
              </button>
              {emojiOpen ? (
                <div className="absolute bottom-9 left-0 z-20 grid w-52 grid-cols-6 gap-1 rounded-xl border border-line bg-surface p-2 shadow-xl">
                  {QUICK_EMOJIS.map((em) => (
                    <button
                      key={em}
                      type="button"
                      onClick={() => {
                        setText((prev) => `${prev}${em}`);
                        setEmojiOpen(false);
                      }}
                      className="rounded p-1 text-base hover:bg-elevated"
                    >
                      {em}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            <button
              type="button"
              onClick={() => imageInputRef.current?.click()}
              title="Upload image or video"
              aria-label="Upload image or video"
              className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
            >
              <ImagePlus className="h-3.5 w-3.5" />
            </button>
            <input
              ref={imageInputRef}
              type="file"
              accept="image/png,image/jpeg,video/mp4"
              multiple
              hidden
              onChange={handleFileSelected}
            />

            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              title="Attach PDF or Office document"
              aria-label="Attach document"
              className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
            >
              <FileUp className="h-3.5 w-3.5" />
            </button>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.docx,.xlsx,.pptx,.zip,.mp3,.png,.jpg,.jpeg,.mp4"
              multiple
              hidden
              onChange={handleFileSelected}
            />

            {(conversationType === "group" || conversationType === "channel") &&
            onOpenPollCreator ? (
              <button
                type="button"
                id="open-poll-creator-btn"
                onClick={onOpenPollCreator}
                title="Create poll"
                aria-label="Create poll"
                className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
              >
                <BarChart3 className="h-3.5 w-3.5" />
              </button>
            ) : null}

            {onOpenLocationShare ? (
              <button
                type="button"
                id="open-location-share-btn"
                onClick={onOpenLocationShare}
                title="Share location"
                aria-label="Share location"
                className="rounded p-1.5 text-muted hover:bg-elevated hover:text-ink"
              >
                <MapPin className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>

          {/* Voice Note Recorder */}
          <div>
            {recording ? (
              <button
                type="button"
                onClick={stopVoiceRecording}
                className="inline-flex items-center gap-1.5 rounded-lg bg-danger px-2.5 py-1 text-xs font-medium text-white"
              >
                <Square className="h-3 w-3" />
                <span>Stop & Send ({recordSeconds}s)</span>
              </button>
            ) : (
              <button
                type="button"
                onClick={startVoiceRecording}
                title="Record voice message"
                aria-label="Record voice message"
                className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs text-muted hover:bg-elevated hover:text-ink"
              >
                <Mic className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Voice</span>
              </button>
            )}
          </div>
        </div>

        {/* Textarea + Enter-to-send */}
        <div className="flex items-end gap-2 p-2.5">
          <textarea
            id="message-composer-input"
            rows={2}
            placeholder="Write a message... (Enter to send, Shift+Enter for new line)"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              triggerTyping();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void handleSend();
              }
            }}
            className="max-h-36 flex-1 resize-none bg-transparent text-sm text-ink placeholder:text-muted focus:outline-none"
          />
          <Button
            id="send-message-btn"
            type="button"
            size="sm"
            loading={sending}
            disabled={!text.trim() && pendingFiles.length === 0}
            onClick={() => void handleSend()}
          >
            <Send className="h-3.5 w-3.5" />
            <span>Send</span>
          </Button>
        </div>
      </div>
    </div>
  );
}
