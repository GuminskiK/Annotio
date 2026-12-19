import type { User } from "@/api/auth/types";

export type ViewMode = "worker" | "auditor" | "requester";

export function availableViewModes(user: User | null): ViewMode[] {
  if (user?.is_superuser) return ["worker", "auditor", "requester"];
  const roles = user?.roles?.map((role) => role.toLowerCase()) ?? [];
  const modes: ViewMode[] = [];
  if (roles.includes("worker")) modes.push("worker");
  if (roles.includes("auditor")) modes.push("auditor");
  if (roles.includes("requester")) modes.push("requester");
  return modes.length ? modes : ["worker"];
}

export function highestViewMode(user: User | null): ViewMode {
  const modes = availableViewModes(user);
  return modes[modes.length - 1];
}
