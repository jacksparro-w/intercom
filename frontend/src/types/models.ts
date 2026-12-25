export type WorkspaceModule =
  | "chats"
  | "groups"
  | "channels"
  | "stories"
  | "calls"
  | "meetings"
  | "files"
  | "pocket"
  | "directory"
  | "settings"
  | "admin";

export type ColorSchemePreference = "system" | "light" | "dark";

export interface EmployeeProfile {
  id: string;
  user_id: string;
  email: string;
  user_status: string;
  employee_code: string;
  full_name: string;
  department_id: string | null;
  department_name: string | null;
  team_id: string | null;
  team_name: string | null;
  manager_id: string | null;
  manager_name: string | null;
  designation: string;
  contact_number: string | null;
  avatar_url: string | null;
  bio: string | null;
  status_text: string | null;
  availability_status: "available" | "busy" | "in_meeting" | "away" | "offline" | string;
  is_online: boolean;
  joining_date: string | null;
  location_office: string | null;
  roles: string[];
}

export interface AuthUser {
  id: string;
  email: string;
  status: string;
  email_verified: boolean;
  mfa_enabled: boolean;
  onboarding_completed: boolean;
  dnd_enabled: boolean;
  dnd_until: string | null;
  roles: string[];
  permissions: string[];
  csrf_token: string;
  profile: EmployeeProfile | null;
  privacy_settings: {
    show_contact_number?: boolean;
    show_read_receipts?: boolean;
    show_online_status?: boolean;
    story_visibility?: string;
    allow_direct_calls?: boolean;
  };
  notification_preferences: Record<string, boolean>;
}

export interface Department {
  id: string;
  name: string;
  code: string;
  description: string | null;
  manager_id: string | null;
  manager_name: string | null;
  employee_count: number;
}

export interface RoleDefinition {
  id: string;
  slug: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
}

export interface PermissionDefinition {
  id: string;
  code: string;
  module: string;
  description: string;
}

export interface OrgNode {
  user_id: string;
  full_name: string;
  employee_code: string;
  designation: string;
  department_name: string;
  avatar_url: string | null;
  availability_status: string;
  manager_id: string | null;
  direct_reports: OrgNode[];
}

export interface ConversationSummary {
  id: string;
  type: "direct" | "group" | "channel" | "meeting";
  title: string;
  subtitle: string | null;
  avatar_url: string | null;
  peer_user_id: string | null;
  peer_online: boolean;
  peer_availability: string | null;
  group_id: string | null;
  channel_id: string | null;
  channel_category: string | null;
  is_announcement_only: boolean;
  is_pinned: boolean;
  is_archived: boolean;
  is_muted: boolean;
  unread_count: number;
  last_message_preview: string | null;
  last_message_at: string | null;
  member_count: number;
}

export interface FileAttachmentItem {
  id: string;
  file_id: string;
  original_name: string;
  mime_type: string;
  extension: string;
  size_bytes: number;
  attachment_kind: string;
  duration_seconds: number | null;
  download_url: string;
  preview_url: string;
}

export interface ReactionSummary {
  emoji: string;
  count: number;
  user_ids: string[];
  reacted_by_me: boolean;
}

export interface PollOptionSummary {
  id: string;
  option_text: string;
  position: number;
  vote_count: number;
  percentage: number;
  voted_by_me: boolean;
  voter_names: string[];
}

export interface PollSummary {
  id: string;
  conversation_id: string;
  creator_id: string;
  creator_name: string;
  question: string;
  is_multiple_choice: boolean;
  is_anonymous: boolean;
  is_closed: boolean;
  closes_at: string | null;
  total_votes: number;
  options: PollOptionSummary[];
}

export interface LocationShareSummary {
  id: string;
  user_id: string;
  user_name: string;
  conversation_id: string;
  latitude: number;
  longitude: number;
  accuracy_meters: number | null;
  label: string | null;
  is_live: boolean;
  is_active: boolean;
  expires_at: string;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  sender_id: string;
  sender_name: string;
  sender_avatar: string | null;
  sender_designation: string | null;
  reply_to_id: string | null;
  reply_preview: {
    id: string;
    sender_name: string;
    content: string;
  } | null;
  thread_parent_id: string | null;
  thread_reply_count: number;
  forwarded_from_id: string | null;
  client_msg_id: string | null;
  message_type: string;
  content: string;
  metadata_json: Record<string, unknown>;
  is_announcement: boolean;
  is_pinned: boolean;
  is_starred: boolean;
  delivery_status: "sent" | "delivered" | "read";
  attachments: FileAttachmentItem[];
  reactions: ReactionSummary[];
  poll: PollSummary | null;
  location: LocationShareSummary | null;
  edited_at: string | null;
  deleted_at: string | null;
  created_at: string;
}

export interface GroupDetail {
  id: string;
  conversation_id: string;
  owner_id: string;
  department_id: string | null;
  name: string;
  description: string | null;
  avatar_url: string | null;
  permission_policy: Record<string, string>;
  my_role: string;
  members: Array<{
    user_id: string;
    full_name: string;
    designation: string;
    avatar_url: string | null;
    member_role: string;
    is_online: boolean;
  }>;
}

export interface ChannelItem {
  id: string;
  conversation_id: string;
  name: string;
  slug: string;
  category: string;
  description: string | null;
  is_private: boolean;
  is_announcement_only: boolean;
  is_company_wide: boolean;
  comments_enabled: boolean;
  is_joined: boolean;
  my_role: string | null;
  notification_level: string;
  member_count: number;
}

export interface StoryItem {
  id: string;
  author_id: string;
  author_name: string;
  author_designation: string;
  author_avatar: string | null;
  media_type: "text" | "image" | "video";
  media_url: string | null;
  text_content: string | null;
  caption: string | null;
  emoji_badge: string | null;
  background_style: string;
  visibility: string;
  track_views_enabled: boolean;
  is_company_update: boolean;
  view_count: number;
  viewed_by_me: boolean;
  my_reaction: string | null;
  reactions: Record<string, number>;
  viewers: Array<{
    viewer_id: string;
    full_name: string;
    reaction_emoji: string | null;
    viewed_at: string;
  }>;
  created_at: string;
  expires_at: string;
}

export interface CallItem {
  id: string;
  conversation_id: string;
  initiator_id: string;
  initiator_name: string;
  call_type: "audio" | "video";
  is_group_call: boolean;
  livekit_room: string;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  duration_seconds: number;
  created_at: string;
  participants: Array<{
    user_id: string;
    full_name: string;
    state: string;
  }>;
}

export interface MeetingItem {
  id: string;
  host_id: string;
  host_name: string;
  conversation_id: string | null;
  title: string;
  description: string | null;
  meeting_code: string;
  join_url: string;
  livekit_room: string;
  status: string;
  is_instant: boolean;
  waiting_room_enabled: boolean;
  allow_screen_share: boolean;
  recording_enabled: boolean;
  access_level: string;
  scheduled_start: string;
  scheduled_end: string;
  my_role: string | null;
  my_admission_status: string | null;
  participants: Array<{
    user_id: string;
    full_name: string;
    designation: string;
    role: string;
    rsvp_status: string;
    admission_status: string;
    is_muted_by_host: boolean;
  }>;
}

export interface FileLibraryItem {
  id: string;
  uploader_id: string;
  uploader_name: string;
  conversation_id: string | null;
  conversation_title: string | null;
  original_name: string;
  mime_type: string;
  extension: string;
  size_bytes: number;
  visibility_scope: string;
  scan_status: string;
  scan_engine: string;
  download_url: string;
  preview_url: string;
  created_at: string;
}

export interface PocketEntry {
  id: string;
  item_type: "note" | "saved_message" | "link" | "document" | "image";
  folder: string;
  tags: string[];
  title: string;
  content: string;
  url: string | null;
  file_id: string | null;
  file_name: string | null;
  file_url: string | null;
  source_message_id: string | null;
  is_pinned: boolean;
  created_at: string;
  updated_at: string;
}

export interface NotificationItem {
  id: string;
  type: string;
  title: string;
  body: string;
  action_url: string | null;
  payload: Record<string, unknown>;
  read_at: string | null;
  created_at: string;
}
