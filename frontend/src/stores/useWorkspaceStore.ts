import { create } from "zustand";
import type {
  AuthUser,
  ColorSchemePreference,
  WorkspaceModule,
} from "@/types/models";
import { setCsrfToken } from "@/lib/api";

export interface ActiveCallSession {
  callId?: string;
  meetingId?: string;
  title: string;
  roomName: string;
  token: string;
  livekitUrl: string;
  callType: "audio" | "video";
  isMeeting: boolean;
}

export interface IncomingCallAlert {
  callId: string;
  conversationId: string;
  initiatorId: string;
  initiatorName: string;
  callType: "audio" | "video";
  isGroupCall: boolean;
}

interface WorkspaceState {
  user: AuthUser | null;
  authChecked: boolean;
  activeModule: WorkspaceModule;
  selectedConversationId: string | null;
  sidebarCollapsed: boolean;
  mobileView: "list" | "detail";
  globalSearchOpen: boolean;
  notificationsDrawerOpen: boolean;
  colorScheme: ColorSchemePreference;

  onlineUserIds: Record<string, boolean>;
  typingByConversation: Record<string, Record<string, string>>;
  wsConnected: boolean;

  activeCall: ActiveCallSession | null;
  incomingCall: IncomingCallAlert | null;

  setUser: (user: AuthUser | null) => void;
  setAuthChecked: (checked: boolean) => void;
  setActiveModule: (mod: WorkspaceModule) => void;
  selectConversation: (conversationId: string | null) => void;
  toggleSidebar: () => void;
  setMobileView: (view: "list" | "detail") => void;
  setGlobalSearchOpen: (open: boolean) => void;
  setNotificationsDrawerOpen: (open: boolean) => void;
  setColorScheme: (scheme: ColorSchemePreference) => void;

  setWsConnected: (connected: boolean) => void;
  setUserOnline: (userId: string, online: boolean) => void;
  setOnlineUsersSnapshot: (userIds: string[]) => void;
  setUserTyping: (
    conversationId: string,
    userId: string,
    userName: string,
    isTyping: boolean
  ) => void;

  setActiveCall: (session: ActiveCallSession | null) => void;
  setIncomingCall: (alert: IncomingCallAlert | null) => void;
}

export function applyColorSchemeToDocument(scheme: ColorSchemePreference): void {
  if (typeof document === "undefined") return;
  const meta = document.querySelector('meta[name="color-scheme"]');
  const metaValue = scheme === "system" ? "light dark" : scheme;
  if (meta) {
    meta.setAttribute("content", metaValue);
  }
  try {
    if (scheme === "system") {
      localStorage.removeItem("color-scheme");
    } else {
      localStorage.setItem("color-scheme", scheme);
    }
  } catch {
    // Ignore storage restriction errors
  }
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  user: null,
  authChecked: false,
  activeModule: "chats",
  selectedConversationId: null,
  sidebarCollapsed: false,
  mobileView: "list",
  globalSearchOpen: false,
  notificationsDrawerOpen: false,
  colorScheme: "system",

  onlineUserIds: {},
  typingByConversation: {},
  wsConnected: false,

  activeCall: null,
  incomingCall: null,

  setUser: (user) => {
    setCsrfToken(user?.csrf_token ?? null);
    set({ user });
  },
  setAuthChecked: (authChecked) => set({ authChecked }),
  setActiveModule: (activeModule) =>
    set({
      activeModule,
      mobileView: "list",
    }),
  selectConversation: (selectedConversationId) =>
    set({
      selectedConversationId,
      mobileView: selectedConversationId ? "detail" : "list",
    }),
  toggleSidebar: () =>
    set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setMobileView: (mobileView) => set({ mobileView }),
  setGlobalSearchOpen: (globalSearchOpen) => set({ globalSearchOpen }),
  setNotificationsDrawerOpen: (notificationsDrawerOpen) =>
    set({ notificationsDrawerOpen }),
  setColorScheme: (colorScheme) => {
    applyColorSchemeToDocument(colorScheme);
    set({ colorScheme });
  },

  setWsConnected: (wsConnected) => set({ wsConnected }),
  setUserOnline: (userId, online) =>
    set((state) => ({
      onlineUserIds: { ...state.onlineUserIds, [userId]: online },
    })),
  setOnlineUsersSnapshot: (userIds) => {
    const map: Record<string, boolean> = {};
    for (const id of userIds) map[id] = true;
    set({ onlineUserIds: map });
  },
  setUserTyping: (conversationId, userId, userName, isTyping) =>
    set((state) => {
      const existing = { ...(state.typingByConversation[conversationId] ?? {}) };
      if (isTyping) {
        existing[userId] = userName;
      } else {
        delete existing[userId];
      }
      return {
        typingByConversation: {
          ...state.typingByConversation,
          [conversationId]: existing,
        },
      };
    }),

  setActiveCall: (activeCall) => set({ activeCall }),
  setIncomingCall: (incomingCall) => set({ incomingCall }),
}));
