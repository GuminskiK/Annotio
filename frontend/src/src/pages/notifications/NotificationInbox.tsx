import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import {
  getMyNotifications,
  markNotificationRead,
  type UserNotification,
} from "@/api/notifications";

export default function NotificationInbox() {
  const [notifications, setNotifications] = useState<UserNotification[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const loadNotifications = useCallback(async () => {
    try {
      setError("");
      setNotifications(await getMyNotifications());
    } catch {
      setError("Could not load notifications.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadNotifications();
  }, [loadNotifications]);

  const handleMarkRead = async (notificationId: string) => {
    try {
      const updated = await markNotificationRead(notificationId);
      setNotifications((current) =>
        current.map((notification) => notification.id === updated.id ? updated : notification),
      );
      window.dispatchEvent(new Event("notifications:changed"));
    } catch {
      setError("Could not mark the notification as read.");
    }
  };

  return (
    <main className="mx-auto w-full max-w-7xl space-y-4 p-6">
      <h1 className="text-2xl font-semibold">Notifications</h1>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Loading notifications...</p>
      ) : notifications.length === 0 ? (
        <p className="text-muted-foreground">You don't have any notifications yet.</p>
      ) : (
        notifications.map((notification) => (
          <Card key={notification.id} className={`flex-row items-stretch justify-between ${notification.read_at ? "opacity-75" : "border-primary"}`}>
            <CardContent className="min-w-0 flex-1 space-y-3 p-4 text-left">
              <p className="w-full whitespace-pre-wrap break-words text-left text-sm">
                {notification.message}
              </p>
              <p className="text-xs text-muted-foreground pt-2">
                {new Date(notification.created_at).toLocaleString("en-US")}
              </p>
            </CardContent>
            <CardHeader className="flex shrink-0 items-center justify-end p-4">
              {!notification.read_at && (
                <Button size="sm" variant="outline" onClick={() => void handleMarkRead(notification.id)}>
                  Mark as read
                </Button>
              )}
              {notification.read_at && (
                <span className="text-xs text-muted-foreground">Read</span>
              )}
            </CardHeader>
          </Card>
        ))
      )}
    </main>
  );
}
