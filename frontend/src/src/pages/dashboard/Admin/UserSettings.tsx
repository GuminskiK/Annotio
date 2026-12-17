import { useParams } from "react-router-dom"
import { updateUserAdmin } from "@/api/auth/users"
import { UserSettingsForm } from "@/components/custom/UserSettingsForm"

export default function UserSettings() {
  const { id } = useParams()
  return (
    <div className="flex flex-col m-10 gap-10">
      <UserSettingsForm onUpdate={async (payload) => {
        if (!id) throw new Error("User ID was not found.")
        return updateUserAdmin(payload, id)
      }} />
    </div>
  )
}
