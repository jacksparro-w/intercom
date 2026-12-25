"use client";

import { useCallback, useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, WS_BASE_URL, apiFetch } from "@/lib/api";
import { useWorkspaceStore } from "@/stores/useWorkspaceStore";

export function useRealtimeSocket(enabled: boolean) {
  const queryClient = useQueryClient();
  const wsRef = useRef<WebSocket | null>(null);
  const lastEventIdRef = useRef<string | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const setWsConnected = useWorkspaceStore((s) => s.setWsConnected);
  const setUserOnline = useWorkspaceStore((s) => s.setUserOnline);
  const setOnlineUsersSnapshot = useWorkspaceStore(
    (s) => s.setOnlineUsersSnapshot
  );
  const setUserTyping = useWorkspaceStore((s) => s.setUserTyping);
  const setIncomingCall = useWorkspaceStore((s) => s.setIncomingCall);
  const setActiveCall = useWorkspaceStore((s) => s.setActiveCall);

  useEffect(() => {
    if (!enabled || typeof window === "undefined") return;
    let unmounted = false;
    let attempt = 0;

    const connect = async () => {
      if (unmounted) return;
      let baseWsUrl = WS_BASE_URL;
      const params = new URLSearchParams();
      if (lastEventIdRef.current) {
        params.set("last_event_id", lastEventIdRef.current);
      }

      if (API_BASE_URL === "" && !process.env.NEXT_PUBLIC_WS_URL) {
        try {
          const ticketResp = await apiFetch<{ ws_url: string; ticket: string }>(
            "/api/auth/ws-ticket"
          );
          baseWsUrl = ticketResp.ws_url;
          params.set("ticket", ticketResp.ticket);
        } catch {
          const delay = Math.min(1000 * 2 ** attempt, 10_000);
          attempt += 1;
          reconnectTimerRef.current = setTimeout(() => void connect(), delay);
          return;
        }
      }

      const qs = params.toString();
      const url = qs ? `${baseWsUrl}?${qs}` : baseWsUrl;

      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        attempt = 0;
        setWsConnected(true);
      };

      ws.onmessage = (evt) => {
        try {
          const packet = JSON.parse(evt.data) as {
            event: string;
            event_id?: string;
            data?: Record<string, unknown>;
          };
          if (packet.event_id) {
            lastEventIdRef.current = packet.event_id;
          }

          const data = packet.data ?? {};
          switch (packet.event) {
            case "connection:ready": {
              const online = Array.isArray(data.online_user_ids)
                ? (data.online_user_ids as string[])
                : [];
              setOnlineUsersSnapshot(online);
              break;
            }
            case "user:online": {
              if (typeof data.user_id === "string") {
                setUserOnline(data.user_id, true);
              }
              break;
            }
            case "user:offline": {
              if (typeof data.user_id === "string") {
                setUserOnline(data.user_id, false);
              }
              break;
            }
            case "user:typing": {
              if (
                typeof data.conversation_id === "string" &&
                typeof data.user_id === "string"
              ) {
                setUserTyping(
                  data.conversation_id,
                  data.user_id,
                  String(data.user_name ?? "Colleague"),
                  Boolean(data.is_typing)
                );
              }
              break;
            }
            case "message:new":
            case "message:updated":
            case "message:deleted":
            case "message:read": {
              const convId =
                typeof data.conversation_id === "string"
                  ? data.conversation_id
                  : undefined;
              if (convId) {
                queryClient.invalidateQueries({
                  queryKey: ["messages", convId],
                });
              }
              queryClient.invalidateQueries({ queryKey: ["conversations"] });
              break;
            }
            case "poll:updated": {
              const convId =
                typeof data.conversation_id === "string"
                  ? data.conversation_id
                  : undefined;
              if (convId) {
                queryClient.invalidateQueries({
                  queryKey: ["messages", convId],
                });
              }
              queryClient.invalidateQueries({ queryKey: ["polls"] });
              break;
            }
            case "notification:new": {
              if (typeof data.id === "string") {
                queryClient.setQueryData<{
                  unread_count: number;
                  items: Array<Record<string, unknown>>;
                }>(["notifications"], (prev) => {
                  if (!prev) return prev;
                  if (prev.items.some((item) => item.id === data.id)) {
                    return prev;
                  }
                  return {
                    unread_count: (prev.unread_count ?? 0) + 1,
                    items: [data, ...prev.items],
                  };
                });
              }
              setTimeout(() => {
                void queryClient.invalidateQueries({
                  queryKey: ["notifications"],
                });
              }, 300);
              if (
                typeof window !== "undefined" &&
                "Notification" in window &&
                Notification.permission === "granted" &&
                document.hidden
              ) {
                new Notification(String(data.title ?? "Sagittariuz Connect"), {
                  body: String(data.body ?? ""),
                });
              }
              break;
            }
            case "call:incoming": {
              setIncomingCall({
                callId: String(data.call_id ?? ""),
                conversationId: String(data.conversation_id ?? ""),
                initiatorId: String(data.initiator_id ?? ""),
                initiatorName: String(data.initiator_name ?? "Colleague"),
                callType: data.call_type === "video" ? "video" : "audio",
                isGroupCall: Boolean(data.is_group_call),
              });
              queryClient.invalidateQueries({ queryKey: ["calls"] });
              break;
            }
            case "call:ended": {
              const endedId = String(data.call_id ?? "");
              const currentIncoming = useWorkspaceStore.getState().incomingCall;
              if (currentIncoming?.callId === endedId) {
                setIncomingCall(null);
              }
              const currentActive = useWorkspaceStore.getState().activeCall;
              if (currentActive?.callId === endedId) {
                setActiveCall(null);
              }
              queryClient.invalidateQueries({ queryKey: ["calls"] });
              break;
            }
            default:
              break;
          }
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onclose = () => {
        setWsConnected(false);
        if (!unmounted) {
          const delay = Math.min(1000 * 2 ** attempt, 10_000);
          attempt += 1;
          reconnectTimerRef.current = setTimeout(connect, delay);
        }
      };
    };

    connect();

    const pingInterval = setInterval(() => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({ action: "ping", req_id: `p-${Date.now()}` })
        );
      }
    }, 25_000);

    return () => {
      unmounted = true;
      clearInterval(pingInterval);
      if (reconnectTimerRef.current) clearTimeout(reconnectTimerRef.current);
      wsRef.current?.close();
    };
  }, [
    enabled,
    queryClient,
    setActiveCall,
    setIncomingCall,
    setOnlineUsersSnapshot,
    setUserOnline,
    setUserTyping,
    setWsConnected,
  ]);

  const sendTyping = useCallback(
    (conversationId: string, isTyping: boolean) => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            action: isTyping ? "typing:start" : "typing:stop",
            req_id: `typ-${Date.now()}`,
            data: { conversation_id: conversationId },
          })
        );
      }
    },
    []
  );

  const ackMessageRead = useCallback(
    (conversationId: string, messageId: string) => {
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            action: "message:ack_read",
            req_id: `rd-${Date.now()}`,
            data: {
              conversation_id: conversationId,
              message_id: messageId,
            },
          })
        );
      }
    },
    []
  );

  return { sendTyping, ackMessageRead };
}
