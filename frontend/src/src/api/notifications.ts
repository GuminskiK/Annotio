import { api } from "./axiosClient";

export type NotificationTarget = "user" | "role" | "all";
export type NotificationRole = "requester" | "worker" | "auditor";

export interface UserNotification {
  id: string;
  message: string;
  created_at: string;
  read_at: string | null;
}

export async function getMyNotifications(): Promise<UserNotification[]> {
  const response = await api.get<UserNotification[]>("/api/notifications/me");
  return response.data;
}

export async function getUnreadNotificationCount(): Promise<number> {
  const response = await api.get<number>("/api/notifications/me/unread-count");
  return response.data;
}

export async function markNotificationRead(notificationId: string): Promise<UserNotification> {
  const response = await api.patch<UserNotification>(`/api/notifications/${notificationId}/read`);
  return response.data;
}

export async function sendNotification(payload: {
  target: NotificationTarget;
  message: string;
  user_id?: string;
  role?: NotificationRole;
}): Promise<{ recipient_count: number }> {
  const response = await api.post<{ recipient_count: number }>("/api/notifications/admin/send", payload);
  return response.data;
}
