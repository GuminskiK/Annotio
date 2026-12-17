import { api } from "@/api/axiosClient";

export type Wallet = {
  user_id: string;
  available_balance: string;
  locked_balance: string;
};

export type SystemWalletTransfer = {
  id: string;
  available_amount: string;
  locked_amount: string;
  created_at: string;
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
  idempotency_key: string | null;
  checkout_url: string | null;
  created_at: string;
  completed_at: string | null;
};

export type StripeConnectStatus = {
  enabled: boolean;
  manual_test_mode: boolean;
  connected: boolean;
  payouts_enabled: boolean;
  currently_due: string[];
  max_payment_operation_amount: string;
};

export async function getWallet(): Promise<Wallet> {
  return (await api.get<Wallet>("/api/wallet")).data;
}

export async function getSystemWallet(): Promise<Wallet> {
  return (await api.get<Wallet>("/api/wallet/system")).data;
}

export async function getSystemWalletTransfers(): Promise<SystemWalletTransfer[]> {
  return (await api.get<SystemWalletTransfer[]>("/api/wallet/system/transfers")).data;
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
  idempotencyKey: string,
): Promise<PaymentOperation> {
  return (
    await api.post<PaymentOperation>(
      "/api/payment-operations",
      { type, amount },
      { headers: { "Idempotency-Key": idempotencyKey } },
    )
  ).data;
}

export async function getStripeConnectStatus(): Promise<StripeConnectStatus> {
  return (await api.get<StripeConnectStatus>("/api/stripe-connect/status")).data;
}

export async function startStripeConnectOnboarding(): Promise<{ url: string }> {
  return (await api.post<{ url: string }>("/api/stripe-connect/onboarding")).data;
}

export async function startPaymentCheckout(operationId: string): Promise<PaymentOperation> {
  return (
    await api.post<PaymentOperation>(`/api/payment-operations/${operationId}/checkout`)
  ).data;
}

export async function processStripeWithdrawal(operationId: string): Promise<PaymentOperation> {
  return (
    await api.post<PaymentOperation>(`/api/payment-operations/${operationId}/process`)
  ).data;
}
