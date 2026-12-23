import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getAdminDisputes, type AdminDispute } from "@/api/assignments";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export default function AdminDisputes() {
  const [disputes, setDisputes] = useState<AdminDispute[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const navigate = useNavigate();

  const loadDisputes = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setDisputes(await getAdminDisputes());
    } catch {
      setError("Could not load open disputes.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDisputes();
  }, [loadDisputes]);

  return (
    <div className="flex h-full w-full flex-col gap-4 text-left">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Open disputes</h1>
          <p className="text-sm text-muted-foreground">
            Review the worker&apos;s response and both sides&apos; statements before deciding.
          </p>
        </div>
      </div>

      {error && (
        <div className="flex items-center justify-between gap-3 rounded-md border border-destructive/40 p-3 text-sm text-destructive">
          <span>{error}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void loadDisputes()}>
            Try again
          </Button>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Task</TableHead>
              <TableHead>Campaign</TableHead>
              <TableHead className="text-right">Action</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading ? (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                  Loading disputes...
                </TableCell>
              </TableRow>
            ) : disputes.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                  No open disputes.
                </TableCell>
              </TableRow>
            ) : disputes.map((dispute) => (
              <TableRow key={dispute.assignment_id}>
                <TableCell className="min-w-40 font-medium">{dispute.task_title}</TableCell>
                <TableCell className="min-w-32">{dispute.campaign_title}</TableCell>
                <TableCell className="text-right">
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => navigate(`/admin/disputes/${dispute.assignment_id}`)}
                  >
                    Review
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
