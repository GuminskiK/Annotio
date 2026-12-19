import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { UserSettingsForm } from "@/components/custom/UserSettingsForm"
import { addMyRole, updateUser, type BusinessRole } from "@/api/auth/users"
import { toast } from "sonner"
import { useAuth } from "@/context/AuthContext"
import { ProfileAccountClosure } from "./ProfileAccountClosure"
import { ProfileTwoFactor } from "./ProfileTwoFactor"
export default function ProfileSettings() {
  const { user, updateUser: updateAuthUser } = useAuth();
  const [roleUpdating, setRoleUpdating] = useState<BusinessRole | null>(null)

  const handleAddBusinessRole = async (role: Exclude<BusinessRole, "worker">) => {
    if (!user || user.roles?.includes(role)) return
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
      <Card className="space-y-4 p-5">
        <div>
          <h2 className="text-lg font-semibold">Account roles</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            You can add the auditor or requester role. Adding requester also adds auditor; these roles do not remove worker.
          </p>
        </div>
        <div className="flex flex-wrap gap-3 self-center">
          {([
            ["auditor", "Add auditor role"],
            ["requester", "Add requester role"],
          ] as const).map(([role, label]) => {
            const hasRole = user?.roles?.includes(role) ?? false
            return (
              <Button
                key={role}
                type="button"
                variant={hasRole ? "outline" : "default"}
                disabled={hasRole || roleUpdating !== null}
                onClick={() => void handleAddBusinessRole(role)}
              >
                {roleUpdating === role ? "Adding..." : hasRole ? `${label} — added` : label}
              </Button>
            )
          })}
        </div>
      </Card>
      <UserSettingsForm onUpdate={updateUser} />

      <ProfileTwoFactor />

      {/* Two-factor authentication dialog */}
      <ProfileAccountClosure isSuperuser={user?.is_superuser} />
    </div>
  )
}