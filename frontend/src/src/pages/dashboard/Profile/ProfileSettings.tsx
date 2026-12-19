import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { UserSettingsForm } from "@/components/custom/UserSettingsForm"
import { addMyRole, updateUser, type BusinessRole } from "@/api/auth/users"
import { toast } from "sonner"
import { useAuth } from "@/context/AuthContext"
import { ProfileAccountClosure } from "./ProfileAccountClosure"
import { ProfileTwoFactor } from "./ProfileTwoFactor"
import type { User } from "@/api/auth/types"

export function AccountRoles({ user, roleUpdating, onAddRole }: {
  user: User | null;
  roleUpdating: BusinessRole | null;
  onAddRole: (role: Exclude<BusinessRole, "worker">) => void;
}) {
  return (
    <Card className="space-y-4 p-5">
      <div>
        <h2 className="text-lg font-semibold">Account roles</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          You can add the auditor or requester role. Adding requester also adds auditor; these roles do not remove worker.
        </p>
        {user?.is_superuser && (
          <p className="mt-1 text-sm text-muted-foreground">
            Administrators already have access to both roles.
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-3 self-center">
        {([
          ["auditor", "Add auditor role"],
          ["requester", "Add requester role"],
        ] as const).map(([role, label]) => {
          const hasExplicitRole = user?.roles?.includes(role) ?? false
          const hasRole = hasExplicitRole || user?.is_superuser === true
          return (
            <Button
              key={role}
              type="button"
              variant={hasRole ? "outline" : "default"}
              disabled={!user || hasRole || roleUpdating !== null}
              onClick={() => onAddRole(role)}
            >
              {roleUpdating === role
                ? "Adding..."
                : hasExplicitRole
                  ? `${label} — added`
                  : hasRole
                    ? `${label} — admin access`
                    : label}
            </Button>
          )
        })}
      </div>
    </Card>
  )
}

export default function ProfileSettings() {
  const { user, updateUser: updateAuthUser } = useAuth();
  const [roleUpdating, setRoleUpdating] = useState<BusinessRole | null>(null)

  const handleAddBusinessRole = async (role: Exclude<BusinessRole, "worker">) => {
    if (!user || user.is_superuser || user.roles?.includes(role)) return
    setRoleUpdating(role)
    try {
      const updated = await addMyRole(role)
      updateAuthUser({ ...user, roles: updated.roles })
      toast.success(
        role === "auditor"
          ? "Auditor role added."
          : user.roles?.includes("auditor")
            ? "Requester role added."
            : "Requester and auditor roles added.",
      )
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not add the role.")
    } finally {
      setRoleUpdating(null)
    }
  }

  return (
    <div className="flex flex-col m-10 gap-10">
      <AccountRoles user={user} roleUpdating={roleUpdating} onAddRole={(role) => void handleAddBusinessRole(role)} />
      <UserSettingsForm onUpdate={updateUser} />

      <ProfileTwoFactor />

      {/* Two-factor authentication dialog */}
      <ProfileAccountClosure isSuperuser={user?.is_superuser} />
    </div>
  )
}