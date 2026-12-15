export function paymentAttemptStorageKey(
  userId: string,
  type: "DEPOSIT" | "WITHDRAWAL",
  amount: string,
): string {
  return `annotio:payment:${userId}:${type}:${amount}`;
}

export function paymentAttemptKey(
  storage: Storage,
  userId: string,
  type: "DEPOSIT" | "WITHDRAWAL",
  amount: string,
  createKey: () => string,
): { key: string; storageKey: string } {
  const storageKey = paymentAttemptStorageKey(userId, type, amount);
  const key = storage.getItem(storageKey) ?? createKey();
  storage.setItem(storageKey, key);
  return { key, storageKey };
}

export function clearPaymentAttempt(storage: Storage, storageKey: string, key: string): void {
  if (storage.getItem(storageKey) === key) storage.removeItem(storageKey);
}
