import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/context/AuthContext";

function getRoleLandingPath(
  user: ReturnType<typeof useAuth>["user"],
): string {
  if (user?.is_superuser) return "/admin/manage_users";
  const roles = user?.roles?.map((role) => role.toLowerCase()) || [];
  if (roles.includes("client") || roles.includes("requester")) {
    return "/campaigns/mine";
  }
  if (roles.includes("auditor")) return "/auditor/reviews";
  return "/tasks";
}

export default function RoleLandingRedirect() {
  const navigate = useNavigate();
  const { user, isLoading } = useAuth();
  const target = getRoleLandingPath(user);

  useEffect(() => {
    if (isLoading) return;
    const mode =
      target === "/campaigns/mine"
        ? "requester"
        : target === "/auditor/reviews"
          ? "auditor"
          : target === "/tasks"
            ? "worker"
            : null;
    if (mode) sessionStorage.setItem("annotio-view-mode", mode);
    navigate(target, { replace: true });
  }, [isLoading, navigate, target]);

  return <main className="p-8 text-center text-muted-foreground">Ładowanie...</main>;
}
