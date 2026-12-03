# Running HealthSpeak AI on a new Windows laptop

For a local demonstration with **synthetic data only**. The system is a student
prototype and is not clinically validated.

Do this the day before: the downloads are several GB and some steps can take a
while or ask for a restart. After setup, the demo runs without internet access.

All commands are for **PowerShell**, from the repository root unless stated.

## 1. Install the programs

| Program | Used for | Install |
|---|---|---|
| Git | Cloning | `winget install --id Git.Git` |
| Python **3.12**, 64-bit | Backend (other versions are not tested) | `winget install --id Python.Python.3.12` |
| Node.js LTS | Website | `winget install --id OpenJS.NodeJS.LTS` |
| Docker Desktop | PostgreSQL (needs WSL 2; may need a restart) | `winget install --id Docker.DockerDesktop` |
| ffmpeg | Decoding voice recordings | `winget install --id Gyan.FFmpeg` |
| Microsoft C++ Build Tools | Compiling `IndicTransToolkit` (see step 4) | see step 4 |

Open a **new** PowerShell window afterwards and check:
`git --version`, `py -3.12 --version`, `node --version`, `docker version`, `ffmpeg -version`.

## 2. Clone and configure

Clone to a folder **outside OneDrive**.

```powershell
git clone -b presentation/healthspeak-demo-2026-12-04 https://github.com/muktiporwal/healthspeak-ai.git
cd healthspeak-ai
Copy-Item .env.example .env
notepad .env
```

In `.env` change:

- `POSTGRES_PASSWORD`, and the **same** password inside `DATABASE_URL`
  (use letters and digits only, so the address stays valid);
- `SEED_DEMO_PASSWORD` (at least 8 characters).

Keep `APP_ENV=development` for the demo. `.env` is ignored by Git; never commit it.
`CORS_ORIGINS` already allows the website on port 5173.

## 3. Start the database

Start Docker Desktop, then:

```powershell
docker compose up -d --wait
```

`compose.yaml` names the container `healthspeak-db`. On a computer that already has
a HealthSpeak database, **do not run this from a second copy**.

## 4. Install the backend

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Then the speech and translation packages. `IndicTransToolkit` has **no ready-made
Windows package**, so choose one of these first:

- **A. Compile it** (needs internet and several GB of disk):
  ```powershell
  winget install --id Microsoft.VisualStudio.2022.BuildTools --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
  ```
- **B. Use a copy already compiled** on another 64-bit Windows computer with Python
  3.12. On that computer:
  `python -m pip wheel IndicTransToolkit==1.1.1 --no-deps -w wheels`, copy the
  `.whl` file over, and install it here before the next command:
  `.\.venv\Scripts\python.exe -m pip install C:\path\to\the-file.whl`

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-ai.txt
```

This installs the CPU build of PyTorch. **On a laptop with an NVIDIA GPU**
(check with `nvidia-smi`), replace it with the CUDA build, because speech uses
Whisper Medium (several GB; update the NVIDIA driver first; other cards may need a
different build, see <https://pytorch.org>):

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
```

Without an NVIDIA GPU keep the CPU build; Medium then takes about 15 s or more per
short recording, and you must say `-Device cpu` when starting.

## 5. Create the tables, demo accounts and ML models

```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m app.seed
..\.venv\Scripts\python.exe -m app.ml.train
cd ..
```

The ML files are not in Git; `app.ml.train` builds them from the synthetic dataset
in a few moments. Without them the rules still work.

## 6. Get the speech and translation models

Model files are **not** in the repository.

| Model | Needed? | Approximate size |
|---|---|---:|
| `openai/whisper-medium` | Required for voice | 2.9 GB |
| `ai4bharat/indictrans2-indic-en-dist-200M` | Required for Hindi / Urdu / Dogri translation | 0.9 GB |
| `openai/whisper-small` | Optional fallback | 0.9 GB |

Without these the app still runs for typed English.

**Option 1: download.** The translation model is *gated*. Sign in at
<https://huggingface.co>, open
<https://huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M> and accept its
terms. Then create a "Read" access token in your Hugging Face settings.

```powershell
.\.venv\Scripts\hf.exe auth login        # paste the token only into this prompt
cd backend
..\.venv\Scripts\python.exe -m app.ai.download_models --translation
cd ..
```

That downloads both required models. Only if you also want the Small fallback:

```powershell
cd backend
$env:ASR_MODEL_ID = "openai/whisper-small"
$env:ASR_MODEL_REVISION = "973afd24965f72e36ca33b3055d56a652f456b4d"
..\.venv\Scripts\python.exe -m app.ai.download_models
Remove-Item env:ASR_MODEL_ID, env:ASR_MODEL_REVISION
cd ..
```

**Option 2: copy from your other computer** (no internet or token needed). Copy
these folders, with everything inside them, to the same place on the laptop:

```text
%USERPROFILE%\.cache\huggingface\hub\models--openai--whisper-medium
%USERPROFILE%\.cache\huggingface\hub\models--ai4bharat--indictrans2-indic-en-dist-200M
%USERPROFILE%\.cache\huggingface\hub\models--openai--whisper-small       (optional)
```

To keep models elsewhere, set the Windows environment variable `HF_HOME` (not in
`.env`) before downloading and before starting the app.

## 7. Install the website and start

```powershell
npm.cmd ci
powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
```

- Default: **Whisper Medium on the NVIDIA GPU**. The script first loads the model and
  stops with the reason if there is no usable GPU or the files are missing.
- No GPU: `... -File .\start-demo.ps1 -Device cpu` (Medium, slow).
- Fallback, only on purpose: `... -File .\start-demo.ps1 -Speech small -Device cpu`
- Check without starting: `... -File .\start-demo.ps1 -CheckOnly`

| Service | Address |
|---|---|
| Website | <http://localhost:5173> |
| API | <http://127.0.0.1:8000> (docs at `/docs`) |
| PostgreSQL | `127.0.0.1:5432` |

Stop: close the two windows, then `docker compose stop`. **Never** run
`docker compose down -v` unless you mean to delete the database.

## 8. Check everything before the presentation

1. <http://127.0.0.1:8000/api/health/db> reports the database as connected.
2. Log in with each demo account (password: your `SEED_DEMO_PASSWORD`):
   `patient@example.com`, `staff@example.com`, `doctor@example.com`, `admin@example.com`.
3. As staff, open <http://localhost:5173> and check the system health screen, or call
   `GET /api/ai/status?load=true` from `/docs`: speech, translation and ML should be ready.
4. As the patient, type a made-up concern, then record a short made-up sentence
   (allow the microphone). The first voice or translation request is slow because
   the model loads.
5. Submit, then review it as staff.
6. Disconnect from the internet and repeat once.

**One-time codes:** no SMS is sent. With `APP_ENV=development` and the default
console provider, the password-reset code is shown on screen, labelled as
development mode, and printed in the backend window.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `Microsoft Visual C++ 14.0 or greater is required` | Step 4, option A or B |
| `running scripts is disabled` | Start the script with `powershell -ExecutionPolicy Bypass -File ...`; use `npm.cmd`, not `npm` |
| `password authentication failed` | The two passwords in `.env` differ, or the database was first created with an older password |
| Port 5432 already in use | Set `POSTGRES_PORT` and the port inside `DATABASE_URL` to e.g. 5433 |
| Voice or translation *unavailable* | Check `/api/ai/status` for the reason; check step 6 and ffmpeg |
| ML advice missing | Run `app.ml.train`, restart the backend |

## What to say about the system

See [MENTOR_TECHNICAL_REVIEW.md](MENTOR_TECHNICAL_REVIEW.md). In short: emergency
rules are provisional and scored 11 of 20 on the latest fresh sentences; ML is
experimental on synthetic data and the priority model is shadow only; Dogri is
experimental and hidden by default; nothing is clinically validated.
