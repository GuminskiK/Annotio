import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import {
  approvePaymentOperation,
  getPendingPaymentOperations,
  rejectPaymentOperation,
  type PaymentOperation,
} from "@/api/finance";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const money = (amount: string | number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "PLN" }).format(Number(amount));

export default function AdminPaymentOperations() {
  const [operations, setOperations] = useState<PaymentOperation[]>([]);
  const [loading, setLoading] = useState(true);
  const [processingId, setProcessingId] = useState<string | null>(null);

  const loadPending = useCallback(async () => {
    setLoading(true);
    try {
      setOperations(await getPendingPaymentOperations());
    } catch {
      toast.error("Could not load pending operations.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPending();
  }, [loadPending]);

  const process = async (operation: PaymentOperation, action: "approve" | "reject") => {
    const actionLabel = action === "approve" ? "approve" : "reject";
    if (!window.confirm(`Are you sure you want to ${actionLabel} this payment operation?`)) return;

    setProcessingId(operation.id);
    try {
      if (action === "approve") await approvePaymentOperation(operation.id);
      else await rejectPaymentOperation(operation.id);
      toast.success(action === "approve" ? "The operation was approved." : "The operation was rejected.");
      await loadPending();
    } catch {
      toast.error("Could not update the operation.");
    } finally {
      setProcessingId(null);
    }
  };

  return (
    <section className="flex h-full min-h-0 flex-col gap-5 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Payment operations</h1>
        <p className="text-sm text-muted-foreground">Manually review pending deposits and withdrawals.</p>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {loading ? <p className="text-sm text-muted-foreground">Loading operations...</p> : operations.length === 0 ? (
          <Card><CardContent className="py-6 text-sm text-muted-foreground">No operations are waiting for a decision.</CardContent></Card>
        ) : operations.map((operation) => (
          <Card key={operation.id}>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle className="text-base">{operation.type === "DEPOSIT" ? "Deposit" : "Withdrawal"} · {money(operation.amount)}</CardTitle>
                <p className="mt-1 text-sm text-muted-foreground">{operation.username} · {operation.user_id}</p>
                <p className="mt-1 text-xs text-muted-foreground">{new Date(operation.created_at).toLocaleString("en-US")} · ID: {operation.id}</p>
              </div>
              <div className="flex gap-2">
                <Button
                  disabled={processingId !== null}
                  onClick={() => void process(operation, "approve")}
                >
                  {processingId === operation.id ? "Processing..." : "Approve"}
                </Button>
                <Button
                  variant="destructive"
                  disabled={processingId !== null}
                  onClick={() => void process(operation, "reject")}
                >
                  Reject
                </Button>
              </div>
            </CardHeader>
          </Card>
        ))}
      </div>
    </section>
  );
}
