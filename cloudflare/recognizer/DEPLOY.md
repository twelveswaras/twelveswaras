# Recognizer on Cloudflare Containers: deploy

Moves the recognizer off the (now unreliable, sleeping) Hugging Face free Space onto a Cloudflare
Container, on the Workers Paid plan already in use. The gateway worker (`twelveswaras-api`) keeps
doing everything else (CORS, D1 logging, R2, /result, /event, /contribute); only its `SPACE_URL`
changes to point here.

## Prerequisites

- **Docker Desktop running** - `wrangler deploy` builds the container image locally and pushes it.
- **Node 22** for wrangler 4 (system node is 16). Use the mise node:
  `export PATH="$HOME/.local/share/mise/installs/node/22.22.0/bin:$PATH"`
- Cloudflare auth: `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` (already in repo `.env`).

## Step 1: build the app bundle

```
cd cloudflare/recognizer
./assemble.sh swara      # the current build; the model is a required argument (dual, carnatic = rollbacks)
npm install
```

`swara` is the live model: 70 raagas (40 Carnatic, 30 Hindustani) with the swara chains, plus the learned Sa
picker (`models/sa_pick.json`, from `python -m tools.train_sa_pick fit`; the build stops if it is missing).
`/health` names the picker in `sa_picker`; `null` there means Sa is Essentia's alone. The first
cutover shipped the Carnatic-only model, to change only where it ran; the dual model followed once
the site had a page for every Hindustani raaga.

## Step 2: deploy the container worker

```
export PATH="$HOME/.local/share/mise/installs/node/22.22.0/bin:$PATH"
export CLOUDFLARE_API_TOKEN=... CLOUDFLARE_ACCOUNT_ID=...     # from .env
npx --yes wrangler@4 deploy
```

Wrangler builds `./Dockerfile` (context = `./app`), pushes the image, and creates the
`twelveswaras-recognizer` worker + `Recognizer` container class. Note the printed
`https://twelveswaras-recognizer.<subdomain>.workers.dev` URL.

## Step 3: verify the container serves recognition

```
curl -s https://twelveswaras-recognizer.<subdomain>.workers.dev/health      # {"status":"ok","raagas":70,"traditions":{"carnatic":40,"hindustani":30},"sa_picker":"sa_pick-..."}
```

First call cold-starts the container (a few seconds, vs HF's ~30s); subsequent calls are warm.

## Step 4: cut the gateway worker over (one line)

In `cloudflare/worker/wrangler.toml`, change:

```
SPACE_URL = "https://twelveswaras-recognizer.<subdomain>.workers.dev"
```

Then redeploy the gateway worker:

```
cd ../worker && npx --yes wrangler@4 deploy
```

Now `twelveswaras.com/api/identify` is served by the Container. **Rollback** = point `SPACE_URL`
at a previously-deployed container version and redeploy the worker. NB the old Hugging Face Space
that used to be the rollback target is gone, so it is no longer a fallback.

## Ship a new model

Rebuild the bundle with the model and redeploy the container; the gateway needs no change (same URL):

```
cd cloudflare/recognizer
./assemble.sh swara     # or dual / carnatic to roll back
npx --yes wrangler@4 deploy
```

Every result the recognizer can name must have a raaga page (`site/raaga/`), or the site's
"How to hear it" link would 404. A model that adds a raaga needs its page first.

## Notes

- Instance size is `standard-1` (4 GiB) in `wrangler.toml`; bump to `standard-2` if warm inference
  is slow. Container usage is billed against the Workers Paid monthly allowance (25 GiB-hours etc.).
- `./app` is gitignored (it contains the model). `assemble.sh`, the Dockerfile, worker, and this
  doc are tracked.
- The container config keys (`[[containers]]`, `instance_type`) are validated by `wrangler deploy`;
  if a key name has changed in your wrangler version, `wrangler deploy` will say so.
