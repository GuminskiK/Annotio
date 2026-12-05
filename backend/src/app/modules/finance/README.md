# Stripe Connect sandbox

Stripe Connect is optional. It is disabled by default; when disabled, wallet
operations keep using the existing administrator-approved manual flow.

## Enable the test integration

Set these variables in the repository `.env` file:

```dotenv
STRIPE_CONNECT_ENABLED=true
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
```

The backend rejects live-mode secret keys while this integration is configured
for sandbox use. Create a test-mode Stripe platform account and enable Connect
Accounts v2. Enable BLIK in Stripe payment-method settings to offer it at
Checkout. The backend uses PLN and the existing
`MAX_WITHDRAWAL_AMOUNT_WITHOUT_APPROVAL` setting (200 PLN by default) as the
administrator approval threshold for deposits and withdrawals.

Configure a Stripe webhook for `checkout.session.completed`,
`checkout.session.async_payment_succeeded`,
`checkout.session.async_payment_failed`, and `checkout.session.expired`.
For local development, forward events to
`http://localhost:8000/stripe/webhook` with the Stripe CLI and set the CLI's
signing secret as `STRIPE_WEBHOOK_SECRET`. In the Compose deployment, the
external webhook URL is `https://<host>/api/stripe/webhook`.

## Money flow

- Requesters fund their internal PLN wallet through Stripe Checkout. BLIK and
  cards are requested as payment methods. The wallet is credited only after a
  verified Stripe webhook confirms successful payment.
- Users can open Stripe-hosted onboarding to provide identity and bank details.
  Annotio does not provide a Stripe Dashboard login. Funds are transferred to
  the connected account; Stripe pays them out to its verified bank account
  according to the account's payout schedule. BLIK is not a payout method.
- Operations over the approval threshold appear in the admin queue and create
  in-app notifications for administrators. Large deposits are not charged
  until approved; large withdrawals reserve wallet funds until approved or
  rejected.
- Stripe operations transfer funds only when enabled. No Stripe requests are
  made in the disabled/manual mode.

This is a test-mode integration, not a production-ready accounting or
compliance setup. Apply the schema changes with `alembic upgrade head`.
