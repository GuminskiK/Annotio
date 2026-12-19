import { useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { Bell, ListTodo, LogOut, ShieldAlert, User, BriefcaseBusiness, WalletCards } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/context/AuthContext";
import { getUnreadNotificationCount } from "@/api/notifications";

type ViewMode = "worker" | "auditor" | "requester";

export default function AuthenticatedShell() {
  const navigate = useNavigate();
  const location = useLocation();
  const { logout, user } = useAuth();
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const businessRoles = useMemo(
    () => user?.roles?.map((role) => role.toLowerCase()) || ["worker"],
    [user?.roles],
  );
  const isAdmin = user?.is_superuser === true;
  const availableModes = useMemo<ViewMode[]>(() => {
    if (isAdmin) return ["worker", "auditor", "requester"];
    const modes: ViewMode[] = [];
    if (businessRoles.includes("worker")) modes.push("worker");
    if (businessRoles.includes("auditor")) modes.push("auditor");
    if (businessRoles.includes("requester")) {
      modes.push("requester");
    }
    return modes.length > 0 ? modes : ["worker"];
  }, [businessRoles, isAdmin]);
  const [viewMode, setViewMode] = useState<ViewMode>(() => {
    const stored = sessionStorage.getItem("annotio-view-mode") as ViewMode | null;
    return stored && availableModes.includes(stored) ? stored : availableModes[0];
  });

  useEffect(() => {
    if (!availableModes.includes(viewMode)) {
      setViewMode(availableModes[0]);
    }
  }, [availableModes, viewMode]);

  useEffect(() => {
    if (!user) return;
    const refreshUnreadCount = () => {
      getUnreadNotificationCount()
        .then(setUnreadNotifications)
        .catch(() => setUnreadNotifications(0));
    };
    refreshUnreadCount();
    window.addEventListener("notifications:changed", refreshUnreadCount);
    return () => window.removeEventListener("notifications:changed", refreshUnreadCount);
  }, [user, location.pathname]);

  const changeView = (mode: ViewMode) => {
    setViewMode(mode);
    sessionStorage.setItem("annotio-view-mode", mode);
    navigate(mode === "requester" ? "/campaigns/mine" : mode === "auditor" ? "/auditor/reviews" : "/tasks");
  };

  const handleLogout = async () => {
    if (await logout()) navigate("/");
  };

  const avatarUrl = user?.avatar_url;
  const onTasks = location.pathname.startsWith("/tasks");

  return (
    <div className={location.pathname.startsWith("/profile") ? "flex h-dvh flex-col bg-background" : "min-h-screen bg-background"}>
      <header className="sticky top-0 z-30 shrink-0 border-b bg-background/95 px-4 py-3 backdrop-blur sm:px-6">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
          <button className="text-xl font-bold tracking-tight" onClick={() => navigate("/home")}>Annotio</button>
          <div className="flex items-center gap-2">
            <label className="sr-only" htmlFor="view-mode">View mode</label>
            <select id="view-mode" className="h-9 rounded-md border bg-background px-3 text-sm" value={viewMode} onChange={(event) => changeView(event.target.value as ViewMode)}>
              {availableModes.map((mode) => <option key={mode} value={mode}>{mode === "worker" ? "Worker" : mode === "auditor" ? "Auditor" : "Requester"}</option>)}
            </select>
            {viewMode === "worker" && <Button variant={onTasks ? "secondary" : "ghost"} size="sm" onClick={() => navigate("/tasks")}><ListTodo className="mr-2 h-4 w-4" />Tasks</Button>}
            {viewMode !== "requester" && <Button variant={location.pathname === "/assignments" ? "secondary" : "ghost"} size="sm" onClick={() => navigate("/assignments")}><ListTodo className="mr-2 h-4 w-4" />Assignments</Button>}
            {viewMode === "auditor" && <Button variant={location.pathname === "/auditor/reviews" ? "secondary" : "ghost"} size="sm" onClick={() => navigate("/auditor/reviews")}><ListTodo className="mr-2 h-4 w-4" />Reviews</Button>}
            {viewMode === "requester" && <>
              <Button variant="ghost" size="sm" onClick={() => navigate("/campaigns/mine")}><BriefcaseBusiness className="mr-2 h-4 w-4" />My campaigns</Button>
              <Button variant="ghost" size="sm" onClick={() => navigate("/my-tasks")}><ListTodo className="mr-2 h-4 w-4" />My tasks</Button>
              <Button variant={location.pathname === "/exports" ? "secondary" : "ghost"} size="sm" onClick={() => navigate("/exports")}><ListTodo className="mr-2 h-4 w-4" />Exports</Button>
            </>}
            <Button variant={location.pathname === "/wallet" ? "secondary" : "ghost"} size="sm" onClick={() => navigate("/wallet")}><WalletCards className="mr-2 h-4 w-4" />Wallet</Button>
            {isAdmin && <Button variant="ghost" size="sm" onClick={() => navigate("/admin")}><ShieldAlert className="mr-2 h-4 w-4" />Admin</Button>}
            <Button
              variant="ghost"
              size="icon"
              title={unreadNotifications > 0 ? `${unreadNotifications} unread notifications` : "Notifications"}
              aria-label="Notifications"
              className="relative"
              onClick={() => navigate("/notifications")}
            >
              <Bell className="h-4 w-4" />
              {unreadNotifications > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-destructive px-1 text-[10px] text-destructive-foreground">
                  {unreadNotifications > 99 ? "99+" : unreadNotifications}
                </span>
              )}
            </Button>
            <button className="flex items-center gap-2 rounded-md px-2 py-1 hover:bg-muted" onClick={() => navigate("/profile")}>
              <span className="flex h-8 w-8 items-center justify-center overflow-hidden rounded-full border bg-muted">{avatarUrl ? <img src={avatarUrl} alt="Avatar" className="h-full w-full object-cover" /> : <User className="h-4 w-4" />}</span>
              <span className="hidden text-sm font-medium sm:inline">{user?.username || "User"}</span>
            </button>
            <Button variant="ghost" size="icon" title="Log out" onClick={handleLogout}><LogOut className="h-4 w-4" /></Button>
          </div>
        </div>
      </header>
      <Outlet />
    </div>
  );
}
