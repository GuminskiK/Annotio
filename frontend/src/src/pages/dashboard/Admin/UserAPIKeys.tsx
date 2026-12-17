import { useEffect, useState } from "react"
import { useParams } from "react-router-dom"
import { toast } from "sonner"
import { deleteApiKey, getUserApiKeys } from "@/api/auth/apikeys"
import type { APIKey } from "@/api/auth/types"
import { ApiKeysTable } from "@/components/custom/ApiKeysTable"

export default function UserAPIKeys() {
  const { id } = useParams()
  const [apiKeys, setApiKeys] = useState<APIKey[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState("")

  useEffect(() => {
    setApiKeys([])
    setError("")
    if (!id) {
      setError("User ID was not found.")
      setIsLoading(false)
      return
    }
    let active = true
    setIsLoading(true)
    getUserApiKeys(id)
      .then((result) => { if (active) setApiKeys(result) })
      .catch(() => { if (active) setError("Could not load API keys.") })
      .finally(() => { if (active) setIsLoading(false) })
    return () => { active = false }
  }, [id])

  const remove = async (keyId: string) => {
    try {
      await deleteApiKey(keyId)
      setApiKeys((current) => current.filter((key) => key.id !== keyId))
    } catch {
      toast.error("Could not delete the API key.")
    }
  }
  return <div className="flex flex-col h-full w-full text-left">
    <div className="text-2xl font-bold mb-4">Your API Keys</div>
    <ApiKeysTable apiKeys={apiKeys} isLoading={isLoading} error={error} onDelete={remove} />
  </div>
}
