import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MessageComposer } from "@/components/messaging/MessageComposer";

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({ id: "msg-1" }),
  uploadFileWithProgress: vi.fn(),
  ApiError: class extends Error {
    detail = "error";
  },
}));

describe("Phase 2 — MessageComposer UX", () => {
  it("supports Enter to send, Shift+Enter newline, and reply preview banner", async () => {
    const onTyping = vi.fn();
    const onSent = vi.fn();
    const onClearReply = vi.fn();

    render(
      <MessageComposer
        conversationId="conv-123"
        conversationType="group"
        replyTo={{
          id: "m-parent",
          conversation_id: "conv-123",
          sender_id: "u-1",
          sender_name: "Ananya Sharma",
          sender_avatar: null,
          sender_designation: "Team Lead",
          reply_to_id: null,
          reply_preview: null,
          thread_parent_id: null,
          thread_reply_count: 0,
          forwarded_from_id: null,
          client_msg_id: null,
          message_type: "text",
          content: "Please share sprint metrics",
          metadata_json: {},
          is_announcement: false,
          is_pinned: false,
          is_starred: false,
          delivery_status: "read",
          attachments: [],
          reactions: [],
          poll: null,
          location: null,
          edited_at: null,
          deleted_at: null,
          created_at: new Date().toISOString(),
        }}
        onClearReply={onClearReply}
        onMessageSent={onSent}
        onTyping={onTyping}
      />
    );

    expect(
      screen.getByText("Replying to Ananya Sharma")
    ).toBeInTheDocument();

    const textarea = screen.getByPlaceholderText(/Write a message/i);
    fireEvent.change(textarea, { target: { value: "Sprint velocity is 48pts" } });
    expect(onTyping).toHaveBeenCalledWith(true);

    // Shift+Enter does NOT submit
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: true });
    expect(onSent).not.toHaveBeenCalled();

    // Enter submits
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: false });
    await vi.waitFor(() => expect(onSent).toHaveBeenCalled());
  });
});
