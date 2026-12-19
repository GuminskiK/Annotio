import { useEffect } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { useAuth } from "@/context/AuthContext";
import { highestViewMode, type ViewMode } from "./viewMode";

function getRoleLandingPath(
  user: ReturnType<typeof useAuth>["user"],
): string {
  if (user?.is_superuser) return "/admin/manage_users";
  const mode = highestViewMode(user);
  if (mode === "requester") {
    return "/campaigns/mine";
  }
  if (mode === "auditor") return "/auditor/reviews";
  return "/tasks";
}

export default function RoleLandingRedirect() {
  const navigate = useNavigate();
  const { user, isLoading } = useAuth();
  const { selectViewMode } = useOutletContext<{ selectViewMode: (mode: ViewMode) => void }>();
  const target = getRoleLandingPath(user);
  const mode = highestViewMode(user);

  useEffect(() => {
    if (isLoading) return;
    selectViewMode(mode);
    navigate(target, { replace: true });
  }, [isLoading, mode, navigate, selectViewMode, target]);

  return <main className="p-8 text-center text-muted-foreground">Loading...</main>;
}
