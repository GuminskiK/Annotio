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

Put media files in `backend/scripts/demo_media/`; the script creates this folder if it
does not exist. To seed every media-backed task, include at least one image, one audio
file, and one video. For example:

```text
backend/scripts/demo_media/
  questionnaire-photo.jpg
  image.jpg
  audio.wav
  video.mp4
  annotation-image.jpg
  annotation-audio.wav
  annotation-video.mp4
```

The script creates the questionnaire without a file every time. It adds the photo
questionnaire and the regular/annotation image, audio, and video tasks when matching
media is available. If a task-specific filename is absent, it reuses the first
alphabetically sorted file of that media type. Missing media types are skipped with a
message; add the files and run the seed again to create them. All these tasks are added
to the active `Annotio — kampania demonstracyjna` campaign. Media are uploaded from
disk to object storage without loading whole videos into memory.
