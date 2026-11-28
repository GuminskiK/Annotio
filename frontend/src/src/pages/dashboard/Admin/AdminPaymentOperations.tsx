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
  new Intl.NumberFormat("pl-PL", { style: "currency", currency: "PLN" }).format(Number(amount));

export default function AdminPaymentOperations() {
  const [operations, setOperations] = useState<PaymentOperation[]>([]);
  const [loading, setLoading] = useState(true);
  const [processingId, setProcessingId] = useState<string | null>(null);

  const loadPending = useCallback(async () => {
    setLoading(true);
    try {
      setOperations(await getPendingPaymentOperations());
    } catch {
      toast.error("Nie udało się pobrać oczekujących operacji.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPending();
  }, [loadPending]);

  const process = async (operation: PaymentOperation, action: "approve" | "reject") => {
    const actionLabel = action === "approve" ? "zatwierdzić" : "odrzucić";
    if (!window.confirm(`Czy na pewno chcesz ${actionLabel} tę operację płatniczą?`)) return;

    setProcessingId(operation.id);
    try {
      if (action === "approve") await approvePaymentOperation(operation.id);
      else await rejectPaymentOperation(operation.id);
      toast.success(action === "approve" ? "Operacja została zatwierdzona." : "Operacja została odrzucona.");
      await loadPending();
    } catch {
      toast.error("Nie udało się zaktualizować operacji.");
    } finally {
      setProcessingId(null);
    }
  };

  return (
    <section className="flex h-full min-h-0 flex-col gap-5 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Operacje płatnicze</h1>
        <p className="text-sm text-muted-foreground">Ręczna weryfikacja oczekujących wpłat i wypłat.</p>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        {loading ? <p className="text-sm text-muted-foreground">Ładowanie operacji...</p> : operations.length === 0 ? (
          <Card><CardContent className="py-6 text-sm text-muted-foreground">Brak operacji oczekujących na decyzję.</CardContent></Card>
        ) : operations.map((operation) => (
          <Card key={operation.id}>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle className="text-base">{operation.type === "DEPOSIT" ? "Wpłata" : "Wypłata"} · {money(operation.amount)}</CardTitle>
                <p className="mt-1 text-sm text-muted-foreground">{operation.username} · {operation.user_id}</p>
                <p className="mt-1 text-xs text-muted-foreground">{new Date(operation.created_at).toLocaleString()} · ID: {operation.id}</p>
              </div>
              <div className="flex gap-2">
                <Button
                  disabled={processingId !== null}
                  onClick={() => void process(operation, "approve")}
                >
                  {processingId === operation.id ? "Przetwarzanie..." : "Zatwierdź"}
                </Button>
                <Button
                  variant="destructive"
                  disabled={processingId !== null}
                  onClick={() => void process(operation, "reject")}
                >
                  Odrzuć
                </Button>
              </div>
            </CardHeader>
          </Card>
        ))}
      </div>
    </section>
  );
}
