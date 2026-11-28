import { api } from "@/api/axiosClient";

export type Wallet = {
  user_id: string;
  available_balance: string;
  locked_balance: string;
};

export type Transaction = {
  id: string;
  wallet_id: string;
  amount: string;
  type: "DEPOSIT" | "WITHDRAWAL" | "PAYOUT" | "LOCK_FUNDS" | "RELEASE_FUNDS";
  status: string;
  reference_id: string | null;
  description: string | null;
  created_at: string;
};

export type PaymentOperation = {
  id: string;
  user_id: string;
  username?: string;
  amount: string;
  type: "DEPOSIT" | "WITHDRAWAL";
  status: "PENDING" | "COMPLETED" | "FAILED";
  provider: string;
  provider_reference: string | null;
  created_at: string;
  completed_at: string | null;
};

export async function getWallet(): Promise<Wallet> {
  return (await api.get<Wallet>("/api/wallet")).data;
}

export async function getUserTransactions(userId: string): Promise<Transaction[]> {
  return (await api.get<Transaction[]>(`/api/transactions/user/${userId}`)).data;
}

export async function getMyPaymentOperations(): Promise<PaymentOperation[]> {
  return (await api.get<PaymentOperation[]>("/api/payment-operations/mine")).data;
}

export async function createPaymentOperation(
  type: PaymentOperation["type"],
  amount: string,
): Promise<PaymentOperation> {
  return (
    await api.post<PaymentOperation>(
      "/api/payment-operations",
      { type, amount },
      { headers: { "Idempotency-Key": crypto.randomUUID() } },
    )
  ).data;
}

export async function getPendingPaymentOperations(): Promise<PaymentOperation[]> {
  return (await api.get<PaymentOperation[]>("/api/payment-operations/pending")).data;
}

export async function approvePaymentOperation(operationId: string): Promise<PaymentOperation> {
  return (
    await api.post<PaymentOperation>(`/api/payment-operations/${operationId}/complete`, {
      provider_reference: `admin-approved-${operationId}`,
    })
  ).data;
}

export async function rejectPaymentOperation(operationId: string): Promise<PaymentOperation> {
  return (await api.post<PaymentOperation>(`/api/payment-operations/${operationId}/reject`)).data;
}
