# Demo data

From the `backend` directory, after applying migrations to a development database:

```powershell
$env:ANNOTIO_DEMO_PASSWORD = "Use-A-Unique-Development-Password1!"
python -m scripts.seed_demo_data --confirm-development
```

Both demo accounts use the supplied password:

- `annotio_demo_requester` — requester and worker, wallet, draft and active campaigns.
- `annotio_demo_auditor` — auditor and worker, wallet, review queue and assignment history.

The seed is repeatable and does not drop tables or overwrite existing passwords or wallet
balances. It refuses to modify non-empty wallets when their demo ledger is missing. Do not
run it against production; the confirmation flag and password are both required.
