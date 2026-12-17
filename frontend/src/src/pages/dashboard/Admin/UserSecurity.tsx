import { useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import { toast } from "sonner"
import { deleteSession, getUserSessions } from "@/api/auth/sessions"
import type { Session } from "@/api/auth/types"
import { SessionsTable } from "@/components/custom/SessionsTable"

export default function UserSecurity() {
  const { id } = useParams()
  const [sessions, setSessions] = useState<Session[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    setSessions([])
    setError("")
    if (!id) {
      setError("User ID was not found.")
      setIsLoading(false)
      return
    }
    let active = true
    setIsLoading(true)
    getUserSessions(id)
      .then((result) => { if (active) setSessions(result) })
      .catch(() => { if (active) setError("Could not load sessions.") })
      .finally(() => { if (active) setIsLoading(false) })
    return () => { active = false }
  }, [id])

  const logout = async (sessionId: string) => {
    try {
      await deleteSession(sessionId)
      setSessions((current) => current.filter((session) => session.session_id !== sessionId))
    } catch {
      toast.error("Could not log out the session.")
    }
  }
  return <div className="flex flex-col h-full w-full text-left">
    <div className="text-2xl font-bold mb-4">Your sessions</div>
    <SessionsTable sessions={sessions} isLoading={isLoading} error={error} onLogout={logout} />
  </div>
}
