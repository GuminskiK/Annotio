# Stripe Connect sandbox

Payments are unavailable by default. Configure Stripe or explicitly enable the
manual test mode. This integration accepts only Stripe test-mode secret keys; it
is not a production-ready accounting or compliance system.

## Configuration

Set the following environment variables for Stripe sandbox payments:

```dotenv
STRIPE_CONNECT_ENABLED=true
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_CONNECT_WEBHOOK_SECRET=whsec_...
MAX_PAYMENT_OPERATION_AMOUNT=200.00
```

Create a Stripe test platform account with Connect Accounts v2 and enable BLIK
in the Stripe payment-method settings to offer it at Checkout. The amount limit
is in PLN and applies separately to every new deposit and withdrawal. It is
not an aggregate daily limit and can be changed through configuration. No
administrator approval is required.

For isolated tests without Stripe, set `MANUAL_PAYMENT_TEST_MODE=true` while
`STRIPE_CONNECT_ENABLED=false`. Manual deposits and withdrawals complete
immediately and do not move real money. Never enable this mode in an environment
with real users or real balances. Both modes cannot be enabled together.

Existing pending operations created before removal of administrator approval
retain their history. Stripe operations over the current limit are not newly
submitted; a previously sent transfer can still be reconciled. Review any old
manual pending operations and any legacy operations over the limit before
deployment. The old `MAX_WITHDRAWAL_AMOUNT_WITHOUT_APPROVAL` setting no longer
controls payments.

## Stripe flow and recovery

- Requesters deposit through Stripe Checkout using card or BLIK. A verified
  paid event or a Stripe API reconciliation credits the internal wallet.
- Workers complete Stripe-hosted Connect onboarding. A withdrawal reserves
  wallet funds and creates a transfer to the connected account. Transfer
  completion does not mean the later bank payout has completed.
- The frontend retains the same idempotency key for an unsuccessful attempt
  with the same account, type and amount until the server returns a result.
- Configure webhooks for `checkout.session.completed`,
  `checkout.session.async_payment_succeeded`,
  `checkout.session.async_payment_failed`, and `checkout.session.expired`.
  Mismatched events return an error so Stripe can retry.
- Configure a separate Connected accounts event destination for `payout.failed`
  at `/api/stripe/connect-webhook` with `STRIPE_CONNECT_WEBHOOK_SECRET`. Failed
  bank payouts notify administrators
  and, while the Annotio account exists, the worker. Events are deduplicated.
  The administrator can look up the connected account in Stripe Dashboard.
- The background reconciliation worker checks pending Stripe operations after
  two minutes and then every `STRIPE_RECONCILIATION_INTERVAL_SECONDS`
  (default 60). It checks Checkout status and looks up transfers by their unique
  operation group before retrying or settling. Errors are logged as
  `stripe_payment_reconciliation_failed` and must be monitored.
- A new outbound Stripe request is not retried once the operation is 23 hours
  old: Stripe idempotency keys may eventually expire. Existing transfers can
  still be found and settled. Unresolved old operations, mismatches, reversals
  and missing Checkout references require manual investigation; the worker does
  not perform refunds, full bank-payout tracking or full accounting reconciliation.

## Connected account closure

After an Annotio account is deleted, the privacy worker uses its encrypted
connected-account ID to check and close the Stripe account. It checks all payout
pages and waits while a payout is pending or in transit; a recent failed payout
raises an administrator notification. Stripe can also refuse closure for a
remaining balance or pending resources. These normal waits are retried every six
hours and generate an administrator notification after seven days. Other
failures generate a notification after three consecutive attempts; retries
continue. The worker checks whether the account is already closed before each
attempt and removes the encrypted queue entry only after verifying closure.

Administrators can find pending closure IDs and Stripe account IDs in Privacy
monitoring and use Stripe Dashboard contact information to resolve payout
issues. A failed-payout administrator notification includes the Stripe account
ID so that late failures remain actionable even after the closure queue entry
is removed. Event IDs are retained for deduplication. No extra copy of the
user's email is retained in Annotio. A Stripe payout reported as paid can still
later fail; this workflow does not guarantee delivery or replace reconciliation.

For local development forward events to `http://localhost:8000/stripe/webhook`
with the Stripe CLI and configure its signing secret. In Compose the external
webhook URL is `https://<host>/api/stripe/webhook`.
