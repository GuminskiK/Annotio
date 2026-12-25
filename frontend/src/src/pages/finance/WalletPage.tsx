import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { toast } from "sonner";
import axios from "axios";
import { useAuth } from "@/context/AuthContext";
import {
  createPaymentOperation,
  getMyPaymentOperations,
  getStripeConnectStatus,
  getUserTransactions,
  getWallet,
  processStripeWithdrawal,
  startPaymentCheckout,
  startStripeConnectOnboarding,
  type PaymentOperation,
  type StripeConnectStatus,
  type Transaction,
  type Wallet,
} from "@/api/finance";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { clearPaymentAttempt, paymentAttemptKey, paymentAttemptStorageKey } from "@/api/paymentIdempotency";

const money = (amount: string | number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "PLN" }).format(Number(amount));

function clearOperationAttempt(operation: PaymentOperation) {
  if (!operation.idempotency_key) return;
  clearPaymentAttempt(
    localStorage,
    paymentAttemptStorageKey(operation.user_id, operation.type, Number(operation.amount).toFixed(2)),
    operation.idempotency_key,
  );
}

export default function WalletPage() {
  const { user } = useAuth();
  const roles = user?.roles?.map((role) => role.toLowerCase()) ?? [];
  const canDeposit = roles.includes("requester");
  const [wallet, setWallet] = useState<Wallet | null>(null);
  const [transactions, setTransactions] = useState<Transaction[]>([]);
  const [operations, setOperations] = useState<PaymentOperation[]>([]);
  const [connectStatus, setConnectStatus] = useState<StripeConnectStatus | null>(null);
  const [amount, setAmount] = useState("");
  const [type, setType] = useState<"DEPOSIT" | "WITHDRAWAL">("WITHDRAWAL");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  const loadWalletData = useCallback(async () => {
    if (!user?.id) return;
    setLoading(true);
    try {
      const [walletResult, transactionResult, operationResult, connectResult] = await Promise.all([
        getWallet(),
        getUserTransactions(user.id),
        getMyPaymentOperations(),
        getStripeConnectStatus(),
      ]);
      setWallet(walletResult);
      setTransactions(transactionResult);
      setOperations(operationResult);
      setConnectStatus(connectResult);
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
    if (!user?.id) return;
    if (connectStatus && parsedAmount > Number(connectStatus.max_payment_operation_amount)) {
      toast.error(`The maximum per operation is ${money(connectStatus.max_payment_operation_amount)}.`);
      return;
    }
    setSubmitting(true);
    try {
      const normalizedAmount = parsedAmount.toFixed(2);
      const { key, storageKey } = paymentAttemptKey(
        localStorage, user.id, type, normalizedAmount, () => crypto.randomUUID(),
      );
      const operation = await createPaymentOperation(type, normalizedAmount, key);
      clearPaymentAttempt(localStorage, storageKey, key);
      setAmount("");
      if (operation.checkout_url) {
        window.location.assign(operation.checkout_url);
        return;
      }
      if (operation.status === "COMPLETED") {
        toast.success(operation.provider === "manual"
          ? "Test payment completed."
          : "Your withdrawal was transferred to your Stripe payout account.");
      } else if (operation.status === "FAILED") {
        toast.error(operation.type === "WITHDRAWAL" && operation.provider === "stripe"
          ? "The withdrawal failed. Your reserved funds were released."
          : "This payment operation failed.");
      } else {
        toast.success("Your payment request has been created.");
      }
      await loadWalletData();
    } catch (error) {
      const detail = axios.isAxiosError(error) && typeof error.response?.data?.detail === "string"
        ? error.response.data.detail
        : "Could not submit your request. Retry the same amount to safely resume it.";
      toast.error(detail);
      await loadWalletData();
    } finally {
      setSubmitting(false);
    }
  };

  const connectPayoutAccount = async () => {
    try {
      const { url } = await startStripeConnectOnboarding();
      window.location.assign(url);
    } catch {
      toast.error("Could not start Stripe payout account setup.");
    }
  };

  const handleOperationAction = async (operation: PaymentOperation) => {
    try {
      if (operation.type === "DEPOSIT") {
        const checkout = operation.checkout_url
          ? operation
          : await startPaymentCheckout(operation.id);
        clearOperationAttempt(operation);
        if (checkout.checkout_url) window.location.assign(checkout.checkout_url);
      } else {
        const result = await processStripeWithdrawal(operation.id);
        clearOperationAttempt(operation);
        if (result.status === "COMPLETED") {
          toast.success("Your withdrawal was transferred to your Stripe payout account.");
        } else if (result.status === "FAILED") {
          toast.error("The withdrawal failed. Your reserved funds were released.");
        } else {
          toast.info("Your withdrawal is still pending.");
        }
        await loadWalletData();
      }
    } catch {
      toast.error("Could not continue this payment operation.");
      await loadWalletData();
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
      {connectStatus?.enabled && (
        <Card>
          <CardHeader><CardTitle>Stripe payout account</CardTitle></CardHeader>
          <CardContent className="flex flex-col items-start gap-3">
            <p className="text-sm text-muted-foreground">
              {connectStatus.payouts_enabled
                ? "Your account can receive transfers. Stripe sends funds to your verified bank account on its payout schedule; BLIK is for deposits, not withdrawals."
                : connectStatus.connected
                  ? `Verification is incomplete${connectStatus.currently_due.length ? `: ${connectStatus.currently_due.join(", ")}` : "."}`
                  : "Set up a payout account to withdraw your available balance."}
            </p>
            <p className="text-xs text-muted-foreground">
              Stripe hosts identity and bank-detail verification. You do not need a Stripe Dashboard login.
            </p>
            {!connectStatus.payouts_enabled && (
              <Button onClick={() => void connectPayoutAccount()}>
                {connectStatus.connected ? "Continue payout setup" : "Set up payout account"}
              </Button>
            )}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle>New deposit or withdrawal</CardTitle></CardHeader>
        <CardContent>
          {connectStatus && (
            <p className="mb-3 text-sm text-muted-foreground">
              Maximum per operation: {money(connectStatus.max_payment_operation_amount)}.
              {connectStatus.manual_test_mode && " Test mode: no real money is transferred."}
              {!connectStatus.enabled && !connectStatus.manual_test_mode && " Payments are not configured."}
            </p>
          )}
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
              max={connectStatus?.max_payment_operation_amount}
              step="0.01"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder="Amount (PLN)"
              required
            />
            <Button type="submit" disabled={submitting || !connectStatus || (!connectStatus.enabled && !connectStatus.manual_test_mode)}>{submitting ? "Submitting..." : "Submit"}</Button>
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
                {new Date(operation.created_at).toLocaleString("en-US")} · {operation.status === "PENDING" ? "Pending" : operation.status === "COMPLETED" ? "Completed" : "Failed"}
              </span>
              {operation.status === "PENDING" &&
                operation.provider === "stripe" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void handleOperationAction(operation)}
                  >
                    {operation.type === "DEPOSIT" ? "Continue payment" : "Retry withdrawal"}
                  </Button>
                )}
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
