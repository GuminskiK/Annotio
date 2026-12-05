import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { toast } from "sonner";
import { useAuth } from "@/context/AuthContext";
import {
  createPaymentOperation,
  getMyPaymentOperations,
  getUserTransactions,
  getWallet,
  type PaymentOperation,
  type Transaction,
  type Wallet,
} from "@/api/finance";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

const money = (amount: string | number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "PLN" }).format(Number(amount));

export default function WalletPage() {
  const { user } = useAuth();
  const roles = user?.roles?.map((role) => role.toLowerCase()) ?? [];
  const canDeposit = roles.includes("client") || roles.includes("requester");
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [operations, setOperations] = useState<PaymentOperation[]>([]);
  const [amount, setAmount] = useState("");
  const [type, setType] = useState<"DEPOSIT" | "WITHDRAWAL">("WITHDRAWAL");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const loadWalletData = useCallback(async () => {
    if (!user?.id) return;
    setLoading(true);
    try {
      const [walletResult, transactionResult, operationResult] = await Promise.all([
        getWallet(),
        getUserTransactions(user.id),
        getMyPaymentOperations(),
      ]);
      setWallet(walletResult);
      setTransactions(transactionResult);
      setOperations(operationResult);
    } catch {
      toast.error("Could not load wallet data.");
    } finally {
      setLoading(false);
    }
  }, [user?.id]);

  useEffect(() => {
    void loadWalletData();
  }, [loadWalletData]);

  const submitOperation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const parsedAmount = Number(amount);
    if (!Number.isFinite(parsedAmount) || parsedAmount <= 0) {
      toast.error("Enter a valid amount greater than zero.");
      return;
    }
    if (type === "DEPOSIT" && !canDeposit) {
      toast.error("Deposits are only available to requesters.");
      return;
    }
    setSubmitting(true);
    try {
      await createPaymentOperation(type, parsedAmount.toFixed(2));
      setAmount("");
      toast.success("Your payment operation request has been submitted for approval.");
      await loadWalletData();
    } catch {
      toast.error("Could not submit your request. Check your balance and try again.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Wallet and transactions</h1>
        <p className="text-sm text-muted-foreground">Balance, transaction history, and deposit or withdrawal requests.</p>
      </div>
      {wallet && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Card><CardHeader><CardTitle className="text-base">Available balance</CardTitle></CardHeader><CardContent className="text-2xl font-semibold">{money(wallet.available_balance)}</CardContent></Card>
          <Card><CardHeader><CardTitle className="text-base">Locked funds</CardTitle></CardHeader><CardContent className="text-2xl font-semibold">{money(wallet.locked_balance)}</CardContent></Card>
        </div>
      )}
      <Card>
        <CardHeader><CardTitle>New deposit or withdrawal</CardTitle></CardHeader>
        <CardContent>
          <form className="flex flex-col gap-3 sm:flex-row" onSubmit={(event) => void submitOperation(event)}>
            <select
              className="h-9 rounded-md border bg-background px-3 text-sm"
              value={type}
              onChange={(event) => setType(event.target.value as "DEPOSIT" | "WITHDRAWAL")}
            >
              {canDeposit && <option value="DEPOSIT">Deposit</option>}
              <option value="WITHDRAWAL">Withdrawal</option>
            </select>
            <Input
              type="number"
              min="0.01"
              step="0.01"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="Amount (PLN)"
              required
            />
            <Button type="submit" disabled={submitting}>{submitting ? "Submitting..." : "Submit"}</Button>
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Payment operations</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          {operations.length === 0 ? (
            <p className="text-sm text-muted-foreground">No payment operations found.</p>
          ) : operations.map((operation) => (
            <div key={operation.id} className="flex flex-wrap justify-between gap-2 rounded-md border p-3 text-sm">
              <span>{operation.type === "DEPOSIT" ? "Deposit" : "Withdrawal"} · {money(operation.amount)}</span>
              <span className="text-muted-foreground">
                {new Date(operation.created_at).toLocaleString("en-US")} · {operation.status === "PENDING" ? "Pending" : operation.status === "COMPLETED" ? "Completed" : "Rejected"}
              </span>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Transaction history</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          {loading ? <p className="text-sm text-muted-foreground">Loading transaction history...</p> : transactions.length === 0 ? (
            <p className="text-sm text-muted-foreground">No transactions found.</p>
          ) : transactions.map((transaction) => (
            <div key={transaction.id} className="flex flex-wrap items-center justify-between gap-2 border-b py-3 last:border-0">
              <div>
                <p className="font-medium">
                  {transaction.type === "DEPOSIT" ? "Deposit" : transaction.type === "WITHDRAWAL" ? "Withdrawal" : transaction.description || transaction.type}
                </p>
                <p className="text-xs text-muted-foreground">{new Date(transaction.created_at).toLocaleString("en-US")} · {transaction.type}</p>
              </div>
              <span className="font-semibold">{money(transaction.amount)}</span>
            </div>
          ))}
        </CardContent>
      </Card>
    </main>
  );
}
