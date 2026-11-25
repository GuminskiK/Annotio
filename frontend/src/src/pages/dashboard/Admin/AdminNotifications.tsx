import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { getAllUsers } from "@/api/auth/users";
import type { UserReadData } from "@/api/auth/types";
import { sendNotification, type NotificationRole, type NotificationTarget } from "@/api/notifications";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";

export default function AdminNotifications() {
  const [users, setUsers] = useState<UserReadData[]>([]);
  const [target, setTarget] = useState<NotificationTarget>("all");
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<NotificationRole>("worker");
  const [message, setMessage] = useState("");
  const [loadingUsers, setLoadingUsers] = useState(true);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    getAllUsers()
      .then(setUsers)
      .catch(() => toast.error("Nie udało się pobrać użytkowników."))
      .finally(() => setLoadingUsers(false));
  }, []);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSending(true);
    try {
      const result = await sendNotification({
        target,
        message: message.trim(),
        ...(target === "user" ? { user_id: userId } : {}),
        ...(target === "role" ? { role } : {}),
      });
      toast.success(`Wysłano powiadomienie do ${result.recipient_count} użytkowników.`);
      setMessage("");
    } catch {
      toast.error("Nie udało się wysłać powiadomienia.");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Wyślij powiadomienie</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Wiadomość zostanie dodana do skrzynek wybranych użytkowników.
        </p>
      </div>
      <form className="space-y-5" onSubmit={(event) => void handleSubmit(event)}>
        <div className="space-y-2">
          <Label htmlFor="notification-target">Odbiorcy</Label>
          <select
            id="notification-target"
            className="h-9 w-full rounded-md border bg-background px-3 text-sm"
            value={target}
            onChange={(event) => setTarget(event.target.value as NotificationTarget)}
          >
            <option value="all">Wszyscy użytkownicy</option>
            <option value="role">Wybrana rola</option>
            <option value="user">Pojedynczy użytkownik</option>
          </select>
        </div>
        {target === "role" && (
          <div className="space-y-2">
            <Label htmlFor="notification-role">Rola</Label>
            <select
              id="notification-role"
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
              value={role}
              onChange={(event) => setRole(event.target.value as NotificationRole)}
            >
              <option value="worker">Zleceniobiorcy</option>
              <option value="auditor">Audytorzy</option>
              <option value="client">Zleceniodawcy</option>
            </select>
          </div>
        )}
        {target === "user" && (
          <div className="space-y-2">
            <Label htmlFor="notification-user">Użytkownik</Label>
            <select
              id="notification-user"
              className="h-9 w-full rounded-md border bg-background px-3 text-sm"
              value={userId}
              onChange={(event) => setUserId(event.target.value)}
              required
              disabled={loadingUsers}
            >
              <option value="">Wybierz użytkownika</option>
              {users.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.username} ({user.id})
                </option>
              ))}
            </select>
          </div>
        )}
        <div className="space-y-2">
          <Label htmlFor="notification-message">Treść wiadomości</Label>
          <textarea
            id="notification-message"
            className="min-h-40 w-full rounded-md border bg-background px-3 py-2 text-sm"
            value={message}
            onChange={(event) => setMessage(event.target.value)}
            maxLength={5000}
            required
          />
          <p className="text-right text-xs text-muted-foreground">{message.length}/5000</p>
        </div>
        <Button type="submit" disabled={sending || !message.trim() || (target === "user" && !userId)}>
          {sending ? "Wysyłanie..." : "Wyślij powiadomienie"}
        </Button>
      </form>
    </div>
  );
}
