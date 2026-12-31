-- D1 schema for twelveswaras. Apply with:
--   wrangler d1 execute twelveswaras --remote --file cloudflare/schema.sql

-- Result-metadata log. NO audio, no PII. Mirrors the old HF-Dataset logger.
CREATE TABLE IF NOT EXISTS identifications (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  ts            TEXT    NOT NULL,          -- ISO8601
  top1          TEXT,                      -- predicted raaga
  confidence    REAL,
  top3          TEXT,                      -- JSON array of {raaga, confidence}
  tonic_hz      REAL,
  heard_s       REAL,                      -- seconds of audio the SERVER actually analysed (capped at
                                           -- INFER_SECONDS). NB: rows written before 2026-09-14 hold
                                           -- the browser's wall-clock here instead, so duration
                                           -- analysis across that boundary is not comparable.
  no_prediction INTEGER DEFAULT 0,
  country       TEXT,                      -- request.cf.country (coarse geo, not PII)
  referrer      TEXT,                      -- acquisition referrer HOST only (e.g. "www.google.com",
                                           -- "t.co"), never a full URL/path/query; '' -> NULL = direct.
                                           -- On a live DB that predates this column, run once:
                                           --   ALTER TABLE identifications ADD COLUMN referrer TEXT;
  source        TEXT,                      -- 'live' (mic) or 'file' (upload). Without this the two
                                           -- are indistinguishable, and they have different physics.
  elapsed_s     REAL,                      -- the BROWSER's wall-clock. For an upload this is
                                           -- processing time, NOT audio duration. Kept separate from
                                           -- heard_s so the two are never conflated again.
  reason        TEXT                       -- why a no_prediction happened: 'too_short' |
                                           -- 'tonic_failed' | 'no_windows' (from the recognizer) or
                                           -- 'not_sent' | 'no_reply' (from the page). NULL when a raaga was
                                           -- returned. ~46% of sessions end without a prediction and
                                           -- until this column existed the cause was unrecorded.
                                           -- On a live DB that predates these columns, run once:
                                           --   ALTER TABLE identifications ADD COLUMN source TEXT;
                                           --   ALTER TABLE identifications ADD COLUMN elapsed_s REAL;
                                           --   ALTER TABLE identifications ADD COLUMN reason TEXT;
);
CREATE INDEX IF NOT EXISTS idx_ident_ts   ON identifications(ts);
CREATE INDEX IF NOT EXISTS idx_ident_top1 ON identifications(top1);
CREATE INDEX IF NOT EXISTS idx_ident_ref  ON identifications(referrer);

-- Funnel steps. `identifications` records sessions that FINISHED; this records the ones that did
-- not, which is the larger and more useful number. Without it "~100 visitors/day, 0 recognitions"
-- is unreadable: never-tapped-the-orb and tapped-then-gave-up-waiting look identical, and they
-- need opposite fixes. Anonymous by construction: `session` is a random per-TAB token held in
-- sessionStorage, it dies when the tab closes, it is never a cookie and never joined to a person.
-- No audio, no PII. (A crawler that does not run JavaScript never fires `view`, so this is also a
-- truer human traffic count than the bot-inflated edge pageviews.)
CREATE TABLE IF NOT EXISTS events (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  ts       TEXT NOT NULL,               -- ISO8601
  event    TEXT NOT NULL,               -- a funnel step from the allowlist in the worker
                                        -- (FUNNEL_EVENTS: view, listen_start, mic_*, result,
                                        -- correct_*, contribute_*)
                                        -- plus identify_failed, written by the worker itself when
                                        -- a recognition fails (source = the reason, e.g.
                                        -- unreachable, bad_reply:503, rejected:400, error:500)
                                        -- plus use by mode (worker src/usage.js; bots, told by
                                        -- User-Agent, are not counted and the User-Agent is never kept):
                                        --   mcp:<tool>            an MCP tool call (source mcp | cli; country kept)
                                        --   mcp_client:<product>  an MCP initialize, by AI client: claude-code,
                                        --     claude-ai, cursor, windsurf, vscode, chatgpt, codex, gemini,
                                        --     cline, inspector, other (source mcp | cli); never the raw name
                                        --   api:identify, api:contribute  a successful call from neither the
                                        --     site nor the command line (source api)
                                        -- mcp_client:* and api:* rows keep session, country and referrer NULL.
  session  TEXT,                        -- anonymous per-tab token, dies with the tab
  source   TEXT,                        -- 'live' | 'file', where the step has one; the reason for identify_failed;
                                        -- the mode ('mcp' | 'cli' | 'api') for the use counts above
  country  TEXT,                        -- request.cf.country (coarse geo, not PII)
  referrer TEXT                         -- acquisition referrer HOST only, same rule as above
);
CREATE INDEX IF NOT EXISTS idx_events_ts    ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_event ON events(event);
CREATE INDEX IF NOT EXISTS idx_events_sess  ON events(session);

-- Opt-in contributions to the commons. The audio clip is stored PRIVATELY in R2 (used to improve
-- the model and for human verification). By default we publish the improved MODEL and the
-- non-reconstructable FEATURES, never the recording; the raw audio joins a public CC-BY dataset
-- only if the contributor set release_public=1. New rows land split='pending' and never enter
-- training until a human verifies the label (Phase 3). Rights gate: is_own must be 1 to accept.
-- (Supersedes the Phase-0 scaffold {r2_key, declared_raaga, confidence, verified}; that table had
--  no rows, so on the live DB run: DROP TABLE contributions;  then this CREATE.)
CREATE TABLE IF NOT EXISTS contributions (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ts              TEXT    NOT NULL,              -- ISO8601
  r2_key          TEXT    NOT NULL,              -- clip location in the PRIVATE R2 bucket
  audio_sha256    TEXT,                          -- dedup identical uploads
  raaga           TEXT,                          -- confirmed/corrected canonical raaga (the label)
  label_source    TEXT,                          -- 'model_confirmed' | 'contributor_declared'
  model_pred      TEXT,                          -- the model's top-1 guess (surfaces failure cases)
  confidence      REAL,
  tonic_hz        REAL,
  instrument      TEXT,                          -- optional
  is_own          INTEGER NOT NULL DEFAULT 0,    -- rights attestation ("my own performance")
  license         TEXT    DEFAULT 'CC-BY-4.0',
  release_public  INTEGER DEFAULT 0,             -- may the AUDIO go in a public CC-BY dataset?
  consent_version TEXT,                          -- which consent text was agreed to
  country         TEXT,                          -- coarse geo (request.cf.country), not PII
  tradition       TEXT,                          -- 'carnatic' | 'hindustani' (from the contribute
                                                 -- picker's group); NULL if unspecified. On a live
                                                 -- DB that predates this column, run once:
                                                 --   ALTER TABLE contributions ADD COLUMN tradition TEXT;
  credit          TEXT,                          -- optional PUBLIC attribution: a name/handle the
                                                 -- contributor typed to be credited by, shown in
                                                 -- CONTRIBUTORS.md and (for released clips) the CC-BY
                                                 -- dataset. NULL = anonymous (the default). Never PII/
                                                 -- email; the worker (cleanCredit) trims, single-lines
                                                 -- and caps it. On a live DB that predates this column:
                                                 --   ALTER TABLE contributions ADD COLUMN credit TEXT;
  verification_status TEXT DEFAULT 'unverified', -- unverified | community_verified | disputed
  split           TEXT    DEFAULT 'pending',     -- pending | train | val | test | rejected | held
                                                 -- (held: its raaga is not in the model yet; see
                                                 -- pipeline.shelve_commons)
  votes_agree     INTEGER DEFAULT 0,
  votes_disagree  INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_contrib_ts    ON contributions(ts);
CREATE INDEX IF NOT EXISTS idx_contrib_split ON contributions(split);
CREATE INDEX IF NOT EXISTS idx_contrib_sha   ON contributions(audio_sha256);

-- Community verification votes (Phase 3): one row per vote on a pending contribution.
CREATE TABLE IF NOT EXISTS votes (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT    NOT NULL,
  contribution INTEGER NOT NULL,                 -- contributions.id
  vote         TEXT    NOT NULL,                 -- 'agree' | 'disagree' | 'unsure'
  voter        TEXT                              -- optional pseudonymous session id
);
CREATE INDEX IF NOT EXISTS idx_votes_contrib ON votes(contribution);

-- Per-IP counters for the limit on identifying (cloudflare/worker/src/ratelimit.js): /identify and
-- the MCP tool identify_raaga, 100 per address per ten minutes, so a scripted loop cannot keep the
-- recognizer busy for everyone. Same shape as mdshare's rate_limits. One row per address, reused
-- window after window; no IP is kept anywhere else. On the live DB, run once:
--   wrangler d1 execute twelveswaras --remote --file cloudflare/schema.sql
-- (every statement here is IF NOT EXISTS). Until it exists the limit fails open.
CREATE TABLE IF NOT EXISTS rate_limits (
  key       TEXT PRIMARY KEY,   -- "identify:<sha256 of RATE_LIMIT_SALT and the address>"; never the address
  count     INTEGER NOT NULL DEFAULT 0,
  reset_at  INTEGER NOT NULL    -- epoch ms; the window starts again once this has passed
);
