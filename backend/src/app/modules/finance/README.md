# Stripe Connect sandbox

Payments are unavailable by default. Configure Stripe or explicitly enable the
manual test mode. This integration accepts only Stripe test-mode secret keys; it
is not a production-ready accounting or compliance system.

## Configuration

Set the following environment variables for Stripe sandbox payments:

```dotenv
STRIPE_CONNECT_ENABLED=true
MANUAL_PAYMENT_TEST_MODE=false
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_CONNECT_WEBHOOK_SECRET=whsec_...
FRONTEND_URL=https://localhost
MAX_PAYMENT_OPERATION_AMOUNT=200.00
```

Create a Stripe test platform account with Connect Accounts v2 and enable BLIK
in the Stripe payment-method settings to offer it at Checkout. The amount limit
is in PLN and applies separately to every new deposit and withdrawal. It is
not an aggregate daily limit and can be changed through configuration. No
administrator approval is required. Checkout requests use Stripe API version
`2026-09-30.endive` and restrict eligible payment methods to card and BLIK.
Test connected accounts assign fee collection and negative-balance
responsibility to the platform. This is a sandbox-only choice and must be
reviewed before any production integration.

For isolated tests without Stripe, set `MANUAL_PAYMENT_TEST_MODE=true` while
`STRIPE_CONNECT_ENABLED=false`. Manual deposits and withdrawals complete
immediately and do not move real money. Never enable this mode in an environment
with real users or real balances. Both modes cannot be enabled together.

Stripe operations over the current limit are not newly submitted; a previously
sent transfer can still be reconciled.

## Local Compose setup

The optional `stripe` Compose profile forwards sandbox events to the backend
over the internal Docker network. It does not expose a public webhook endpoint
and does not require Stripe CLI to be installed on the host.

1. In the root `.env`, set `STRIPE_SECRET_KEY` to the `sk_test_...` key from the
   desired Stripe sandbox. Keep the existing application settings. The CLI
   service rejects missing and non-test keys.
2. Start the listener on its own and check its logs:

   ```powershell
   docker compose --profile stripe up -d stripe-cli
   docker compose logs stripe-cli
   ```

3. Copy the `whsec_...` signing secret shown after `Ready!` into **both**
   `STRIPE_WEBHOOK_SECRET` and `STRIPE_CONNECT_WEBHOOK_SECRET` in `.env`.
   The same CLI listener signs platform and connected-account events. Protect
   the logs as well as `.env`: both contain sensitive configuration.
4. Set `STRIPE_CONNECT_ENABLED=true`, `MANUAL_PAYMENT_TEST_MODE=false`, and
   `FRONTEND_URL=https://localhost` in `.env`, then start or recreate the app:

   ```powershell
   docker compose up -d --build
   ```

   Open `https://localhost` and accept the local development certificate.
   The listener remains running until stopped with
   `docker compose --profile stripe stop stripe-cli`.

Use the same sandbox for the API key and Dashboard. A regular user can add the
requester role in Profile settings, then use Wallet > Deposit to open Stripe
Checkout. Test card `4242 4242 4242 4242`, any future expiry and any three-digit
CVC simulate a successful payment. Never use real card details. Refresh the
wallet to see the completed operation; inspect the CLI and backend logs if it
remains pending. Connect onboarding and withdrawals additionally require a
configured Stripe Connect platform and a verified test connected account.

## Stripe flow and recovery

- Requesters deposit through Stripe Checkout using card or BLIK. A verified
  paid event or a Stripe API reconciliation credits the internal wallet.
- Workers complete Stripe-hosted Connect onboarding. A withdrawal reserves
  wallet funds and creates a transfer to the connected account. Transfer
  completion does not mean the later bank payout has completed.
- A confirmed Stripe `balance_insufficient` transfer failure marks the
  withdrawal failed and releases its reservation. Once the platform's Stripe
  balance is available, the user can create a new withdrawal.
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
  `STRIPE_RECONCILIATION_MIN_AGE_MINUTES` (default 2) and then every `STRIPE_RECONCILIATION_INTERVAL_SECONDS`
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
remaining balance or pending resources. These normal waits are retried every
`STRIPE_CLOSURE_RETRY_HOURS` (default 6) and generate an administrator notification
after `STRIPE_CLOSURE_WAIT_ALERT_DAYS` (default 7). Other failures generate a
notification after `STRIPE_CLOSURE_FAILURE_ALERT_COUNT` (default 3) consecutive attempts; retries
continue. The worker checks whether the account is already closed before each
attempt and removes the encrypted queue entry only after verifying closure.

Administrators can find pending closure IDs and Stripe account IDs in Privacy
monitoring and use Stripe Dashboard contact information to resolve payout
issues. A failed-payout administrator notification includes the Stripe account
ID so that late failures remain actionable even after the closure queue entry
is removed. Event IDs are retained for deduplication. No extra copy of the
user's email is retained in Annotio. A Stripe payout reported as paid can still
later fail; this workflow does not guarantee delivery or replace reconciliation.

For a publicly accessible deployment, configure separate Stripe Dashboard event
destinations at `https://<host>/api/stripe/webhook` and
`https://<host>/api/stripe/connect-webhook`, each with its own signing secret.
