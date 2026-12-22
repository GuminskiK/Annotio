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

## Demo task media

Put these three media files in `backend/scripts/demo_media/`; the script creates this
folder if it does not exist:

```text
backend/scripts/demo_media/
  image.jpg
  sound.wav
  samochod.mp4
```

The image is reused by the photo questionnaire and image tasks, the audio file by the
audio tasks, and the video by the video tasks. The annotation examples cover image boxes,
audio time ranges, and both video boxes and time ranges; range annotations can include
text. Older demo annotation tasks remain unchanged when re-seeding so their existing
answers remain readable. The script also creates a questionnaire
without media. If a preferred filename is absent, it reuses the first alphabetically
sorted file of that media type. Missing media types are skipped with a message; add the
files and run the seed again to create those tasks. All these tasks are added to the
active `Annotio — kampania demonstracyjna` campaign. Media are uploaded from disk to
object storage without loading whole videos into memory.
