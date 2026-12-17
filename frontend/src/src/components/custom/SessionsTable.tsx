import type { Session } from "@/api/auth/types"
import { Button } from "@/components/ui/button"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"

export function SessionsTable({ sessions, isLoading, error, onLogout }: {
  sessions: Session[]
  isLoading: boolean
  error?: string
  onLogout: (id: string) => void
}) {
  return (
    <div className="overflow-x-auto w-full">
      <Table className="w-full">
        <TableHeader><TableRow>
          <TableHead className="w-[80px]">Session ID</TableHead>
          <TableHead className="w-[150px]">Created</TableHead>
          <TableHead className="w-1/3">Device</TableHead>
          <TableHead>IP Address</TableHead>
          <TableHead className="text-right">Action</TableHead>
        </TableRow></TableHeader>
        <TableBody>
          {isLoading || error || sessions.length === 0 ? (
            <TableRow><TableCell colSpan={5} className="text-center py-4">
              {isLoading ? "Loading sessions..." : error || "No active sessions."}
            </TableCell></TableRow>
          ) : sessions.map((session) => (
            <TableRow key={session.session_id}>
              <TableCell className="font-medium">{session.session_id}</TableCell>
              <TableCell className="whitespace-nowrap">{new Date(session.created_at).toLocaleString("en-US")}</TableCell>
              <TableCell className="max-w-[150px] sm:max-w-[250px] whitespace-normal break-words text-xs text-gray-500">{session.device}</TableCell>
              <TableCell className="whitespace-nowrap">{session.ip}</TableCell>
              <TableCell className="text-right"><Button variant="outline" size="sm" onClick={() => onLogout(session.session_id)}>Logout</Button></TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}
