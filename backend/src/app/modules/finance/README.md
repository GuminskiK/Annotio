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
- The background reconciliation worker checks pending Stripe operations after
  two minutes and then every `STRIPE_RECONCILIATION_INTERVAL_SECONDS`
  (default 60). It checks Checkout status and looks up transfers by their unique
  operation group before retrying or settling. Errors are logged as
  `stripe_payment_reconciliation_failed` and must be monitored.
- A new outbound Stripe request is not retried once the operation is 23 hours
  old: Stripe idempotency keys may eventually expire. Existing transfers can
  still be found and settled. Unresolved old operations, mismatches, reversals
  and missing Checkout references require manual investigation; the worker does
  not perform refunds, bank-payout tracking or full accounting reconciliation.

For local development forward events to `http://localhost:8000/stripe/webhook`
with the Stripe CLI and configure its signing secret. In Compose the external
webhook URL is `https://<host>/api/stripe/webhook`.
