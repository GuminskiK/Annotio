import type { APIKey } from "@/api/auth/types"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"

export function ApiKeysTable({ apiKeys, isLoading, error, onDelete }: {
  apiKeys: APIKey[]
  isLoading: boolean
  error?: string
  onDelete: (id: string) => void
}) {
  return (
    <div className="overflow-x-auto w-full">
      <Table className="w-full">
        <TableHeader><TableRow>
          <TableHead className="w-[150px]">Name</TableHead>
          <TableHead>Key Hint</TableHead>
          <TableHead>Created At</TableHead>
          <TableHead>Last Used</TableHead>
          <TableHead className="text-right">Action</TableHead>
        </TableRow></TableHeader>
        <TableBody>
          {isLoading || error || apiKeys.length === 0 ? (
            <TableRow><TableCell colSpan={5} className="text-center py-4">
              {isLoading ? "Loading API keys..." : error || "No active API keys."}
            </TableCell></TableRow>
          ) : apiKeys.map((key) => (
            <TableRow key={key.id}>
              <TableCell className="font-medium">{key.name}</TableCell>
              <TableCell className="font-mono text-xs">{key.key_hint}</TableCell>
              <TableCell>{new Date(key.created_at).toLocaleString("en-US")}</TableCell>
              <TableCell>{key.last_used_at ? new Date(key.last_used_at).toLocaleString("en-US") : "Never"}</TableCell>
              <TableCell className="text-right"><Button variant="outline" size="sm" onClick={() => onDelete(key.id)}>Delete</Button></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
