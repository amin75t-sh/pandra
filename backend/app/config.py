#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Settings via environment (pydantic-settings). Reads the project .env too."""
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # storage
    DATABASE_URL: str = "sqlite:///./output/roadmaps.db"

    # Backend's own reachable origin -- used to build absolute URLs (e.g. figure
    # images referenced from tutor answers) since the frontend runs on a
    # different origin (VITE_API_BASE) and a bare "/media/..." path would
    # resolve against the PAGE's origin, not this server's.
    PUBLIC_BASE_URL: str = "http://127.0.0.1:8680"

    # origin of the shareable referral link (?ref=CODE) -- the web app, not the API
    REFERRAL_LINK_BASE: str = "https://app.pandrabot.ir"

    # phone/OTP auth
    OTP_LENGTH: int = 5                      # digits in the verification code
    OTP_TTL_SECONDS: int = 300              # code lifetime (5 min)
    OTP_DEV_MODE: bool = True               # expose dev_code in the API response (dev_log sender only)
    OTP_SENDER: str = "dev_log"             # delivery backend: "dev_log" | "farazsms"
    OTP_MAX_PER_HOUR: int = 5               # per-phone request rate limit
    OTP_MAX_ATTEMPTS: int = 5               # wrong-code guesses before a code is burned
    AUTH_TOKEN_TTL_SECONDS: int = 60 * 60 * 24 * 30   # bearer token lifetime (30 days)
    # FarazSMS / IranPayamak (OTP_SENDER=farazsms). All three of key, pattern
    # code and line must be set or every OTP request fails closed with a 502.
    FARAZSMS_API_KEY: str = ""              # panel → وب‌سرویس → Api-Key
    FARAZSMS_PATTERN_CODE: str = ""         # approved pattern's code (UID)
    FARAZSMS_PATTERN_VAR: str = "code"      # the variable name in the pattern text
    FARAZSMS_LINE_NUMBER: str = ""          # sender line, e.g. 90008361
    FARAZSMS_TIMEOUT_SECONDS: int = 15

    # roadmap LLM
    ROADMAP_LLM_PROVIDER: str = "openai_compatible"
    ROADMAP_LLM_MODEL: str = "default"
    ROADMAP_LLM_TEMPERATURE: float = 0.2
    ROADMAP_LLM_TIMEOUT_SECONDS: int = 60
    ROADMAP_LESSON_MAX_TOKENS: int = 35000  # per-node lesson budget (complete coverage)
    ROADMAP_QUIZ_MAX_TOKENS: int = 4000     # per-node quiz budget (a handful of MCQs)
    ROADMAP_QUIZ_NUM_QUESTIONS: int = 5     # target question count per node quiz

    # tutor retrieval. A point question ("سینوس ۳۰ درجه چند است؟") is answered
    # from a handful of chunks; a whole-topic ask ("مثلثات") is a chapter, so the
    # router's question_type=broad_learning switches to the wider topic budget.
    TUTOR_RAG_TOP_K: int = 5
    TUTOR_RAG_N_DENSE: int = 20
    TUTOR_RAG_TOPIC_TOP_K: int = 12       # ~12 chunks ≈ what the answer budget fits
    TUTOR_RAG_TOPIC_N_DENSE: int = 40
    # the tutor's conversation memory: "legacy" (last messages from the DB) or
    # "mem0" (backend/app/services/tutor_memory). Flip back to roll back.
    TUTOR_MEMORY: str = "legacy"

    # retrieval
    ROADMAP_RAG_TOP_K: int = 8            # default cap when caller doesn't specify
    ROADMAP_RAG_MAX_TOP_K: int = 20       # absolute cap (cost/context guard)
    ROADMAP_RAG_MIN_K: int = 3            # always keep at least this many (if any exist)
    ROADMAP_RAG_TEACH_K: int = 12         # chapter-pinned teaching set: feed a fuller chapter slice
    ROADMAP_RAG_SCORE_THRESHOLD: float = 0.30  # keep every chunk at/above this rerank score
    ROADMAP_STORE_RAG_TEXT_SNAPSHOT: bool = False
    ROADMAP_ENABLE_RERANKER: bool = False
    ROADMAP_ENABLE_BM25: bool = False
    ROADMAP_EVIDENCE_FIRST_ENABLED: bool = True
    ROADMAP_COVERAGE_DENSE_TOP_K: int = 40
    ROADMAP_COVERAGE_DENSE_MIN_SCORE: float = 0.45
    ROADMAP_COVERAGE_LEXICAL_MIN_SCORE: float = 0.20
    ROADMAP_COVERAGE_MAX_ANCHORS: int = 30
    # dev/legacy only; prod requires an account to meter against. Roadmap
    # generation is the most expensive endpoint in the product, and the
    # generate/generate-stream/generate-structure routes accept an optional
    # bearer token — leaving anonymous generation reachable in production
    # would make the roadmap paywall bypassable by simply omitting the
    # Authorization header, since there is no account to charge a quota to.
    ROADMAP_ALLOW_ANONYMOUS_GENERATION: bool = False

    # ---- Level & XP system (spec §16: these must be configurable, not baked into
    # the client). The level curve + per-event XP table live in xp_config.py; the
    # operational knobs that ops may want to tune per environment live here.
    XP_DAILY_CAP: int = 150                 # max XP a learner can earn per local day
    XP_TIMEZONE: str = "Asia/Tehran"        # "local calendar day" for cap + streak
    XP_ENABLE_BADGES: bool = False          # MVP: off until the badge rules land
    XP_ENABLE_DAILY_CHALLENGE: bool = False # MVP: off until challenge assignment lands
    # shared secret the nightly cron must send as `X-Internal-Token` to
    # POST /internal/daily-challenge/generate; empty means the endpoint always
    # rejects (fail closed, not open, on an unconfigured deployment)
    DAILY_CHALLENGE_INTERNAL_TOKEN: str = ""

    # win-back daily tick: the cron container sends this as X-Internal-Token to
    # POST /internal/winback/tick. Empty keeps the endpoint fail-closed.
    WINBACK_INTERNAL_TOKEN: str = ""

    # final exam bank (docs/superpowers/specs/2026-10-06-final-exam-bank-design.md)
    FINAL_EXAM_ENABLED: bool = False        # off until the first exams are reviewed
    FINAL_EXAM_CHAPTER_MAX_QUESTIONS: int = 30
    FINAL_EXAM_FIGURES_DIR: str = ""        # empty -> <OUTPUT_DIR>/final_exam_figures
    FINAL_EXAM_REPORT_HIDE_THRESHOLD: int = 3   # unresolved reports that hide a question

    # ---- frontend releases (PWA update sheet) ----
    # shared secret the frontend container sends as `X-Internal-Token` to
    # POST /internal/app-releases on startup; empty means the endpoint always
    # rejects (fail closed), and no deploy is ever announced to learners
    APP_RELEASE_INTERNAL_TOKEN: str = ""

    # ---- adaptive learning (docs/plans/adaptive-topic-learning) ----
    ADAPTIVE_LEARNING_ENABLED: bool = False       # public feature gate — every
                                                   # /api/adaptive-sessions, /api/generation-jobs,
                                                   # and /api/catalog route 404s while this is off
    REDIS_URL: str = "redis://localhost:6379/0"
    ADAPTIVE_QUEUE_NAME: str = "adaptive-generation"
    GENERATION_JOB_TIMEOUT_SECONDS: int = 180
    # kill switch: lessons/staging stay active, but adaptation-proposal generation 404s
    ADAPTIVE_ADAPTATION_ENABLED: bool = True
    # internal-rollout allowlist — empty means "no restriction"; non-empty rejects
    # session creation for any topic_id not listed
    ADAPTIVE_ALLOWED_TOPIC_IDS: list[str] = Field(default_factory=list)

    # ---- Tutor image attachments -------------------------------------------
    # Under ./output, which docker-compose already bind-mounts, so uploads
    # survive a container rebuild without a new volume.
    ATTACHMENT_DIR: str = "./output/uploads"
    ATTACHMENT_MAX_BYTES: int = 5 * 1024 * 1024      # 5MB, matched by nginx
    ATTACHMENT_MAX_EDGE: int = 1600                  # server-side downscale cap
    ATTACHMENT_URL_TTL_SECONDS: int = 60 * 30        # signed <img> URL lifetime
    ATTACHMENT_RETENTION_DAYS: int = 30              # then the file is deleted
    # Empty means "generate a random one per process": signed URLs then stop
    # working after a restart, which is a harmless re-fetch, never an open door.
    ATTACHMENT_URL_SECRET: str = ""

    # ---- Tutor voice attachments -------------------------------------------
    VOICE_MAX_BYTES: int = 2 * 1024 * 1024           # 2MB (~60s compressed Opus/MP4)
    VOICE_MAX_DURATION_MS: int = 65_000              # 60s UI cap + tiny jitter margin
    VOICE_URL_TTL_SECONDS: int = 60 * 30             # signed <audio> URL lifetime
    VOICE_RETENTION_DAYS: int = 30

    # ---- staff admin panel (starlette-admin) --------------------------------
    # Fail closed, the same way DAILY_CHALLENGE_INTERNAL_TOKEN does: the panel is
    # mounted only when the flag is on AND a password is set, so an unconfigured
    # deployment can never serve it by accident.
    ADMIN_PANEL_ENABLED: bool = False
    ADMIN_PANEL_PASSWORD: str = ""          # shared staff password; empty => never mounts
    ADMIN_PANEL_BASE_URL: str = "/admin"
    # Signs the admin session cookie. Empty means "random per process", which
    # only costs a re-login after a restart — never an open door.
    ADMIN_PANEL_SECRET: str = ""
    ADMIN_PANEL_SESSION_TTL_SECONDS: int = 60 * 60 * 8   # one working day
    # `Secure` on the admin session cookie. Off by default because the panel is
    # meant to be reached over plain HTTP on the loopback interface (directly on
    # the server, or through an SSH tunnel) — a Secure cookie is not guaranteed
    # to be sent back over that, which shows up as an endless bounce to /login.
    # Turn it on only when the panel is genuinely served over HTTPS.
    ADMIN_PANEL_COOKIE_SECURE: bool = False

    # --- paywall / payments ---
    PAYMENT_GATEWAY: str = "mock"           # mock | zarinpal
    # The mock gateway grants whatever is "bought" for free, so the web
    # channel only offers it when this is explicitly on (dev and tests). With
    # PAYMENT_GATEWAY=mock and this off, web sales are closed: /plans lists no
    # web gateway and checkout refuses, while store channels are unaffected.
    PAYMENT_MOCK_ENABLED: bool = False
    PAYMENT_CALLBACK_BASE_URL: str = ""     # empty => PUBLIC_BASE_URL
    # Before setting this to a real id: services/billing/gateways.py
    # (ZarinpalGateway) has UNVERIFIED UNIT / UNVERIFIED RESPONSE FIELD notes
    # on the amount sent to Zarinpal and read back from it. Confirm both
    # against live Zarinpal docs first -- a wrong guess either fails every
    # real payment or silently accepts one for the wrong price.
    ZARINPAL_MERCHANT_ID: str = ""          # empty keeps zarinpal fail-closed
    ZARINPAL_SANDBOX: bool = True
    # Cafe Bazaar in-app billing (services/billing/gateways.py, BazaarGateway).
    # The API secret is the per-app token from Pishkhan -> the app -> "API
    # پیشخان بازار" (the "new method"). Empty keeps the bazaar channel closed:
    # `available_gateways("bazaar")` then offers nothing, so no Bazaar checkout
    # can start that the server could never verify.
    BAZAAR_PACKAGE_NAME: str = "ir.pandra.bot"
    BAZAAR_API_SECRET: str = ""
    # The app's RSA public key from the same panel (base64, X.509). Optional:
    # with it, a receipt's signature and payload are checked too, which is what
    # stops one learner redeeming a purchase token lifted from another's phone.
    BAZAAR_RSA_PUBLIC_KEY: str = ""
    BAZAAR_TIMEOUT_SECONDS: int = 15

    # Cafe Bazaar dynamic discount (services/billing/discounts.py). The signing
    # key is the "dynamic price" key from Pishkhan and is the real gate: an
    # empty key hides the coupon everywhere and mints no token. The flag is an
    # emergency kill switch only, on by default.
    DISCOUNT_CODES_ENABLED: bool = True
    BAZAAR_DISCOUNT_KEY: str = ""
    CAFEBAZAAR_DISCOUNT_KEY: str = ""      # preferred spelling
    BAZAAR_DISCOUNT_TOKEN_TTL_SECONDS: int = 900
    DISCOUNT_ORDER_TTL_SECONDS: int = 7200
    # Preferred names for the same three settings (they win when set); the
    # BAZAAR_* names above stay as a fallback so an existing deployment's env
    # keeps the channel open. See `_bazaar_aliases`.
    CAFEBAZAAR_API_BASE_URL: str = "https://pardakht.cafebazaar.ir/devapi/v2/api"
    CAFEBAZAAR_PISHKHAN_API_SECRET: str = ""
    CAFEBAZAAR_PACKAGE_NAME: str = ""

    # Myket consumable in-app products. The access token is backend-only and
    # comes from the app's in-app-products page; an empty token keeps the
    # channel closed. The public RSA key is also injected into the Android
    # release build and lets this server independently verify signed receipts.
    MYKET_PACKAGE_NAME: str = "ir.pandra.bot"
    MYKET_ACCESS_TOKEN: str = ""
    MYKET_RSA_PUBLIC_KEY: str = ""
    MYKET_TIMEOUT_SECONDS: int = 15
    MYKET_API_BASE_URL: str = "https://developer.myket.ir/api/partners"

    # --- push notifications (Firebase Cloud Messaging) ---
    # Path to the Firebase project's service-account JSON (console → Project
    # settings → Service accounts → Generate new private key). Empty keeps push
    # fail-closed: devices still register and bind, the panel refuses to send.
    FCM_SERVICE_ACCOUNT_FILE: str = ""
    # How long a device claim minted by the app stays presentable by the web
    # app. It is only ever read off the app's own start URL, so the window is
    # about a student who opens the app logged out and signs in days later.
    DEVICE_CLAIM_MAX_AGE_SECONDS: int = 60 * 60 * 24 * 7
    FCM_TIMEOUT_SECONDS: int = 15
    # A roadmap or lesson that finished while the learner was away earns a push
    # only if they have not opened it after this many minutes. 0 disables the
    # delayed push (the in-app notification row is still written).
    NOTIFICATION_PUSH_DELAY_MINUTES: int = 10
    # Its own RQ queue, listened to before the generation queue, so a two-minute
    # lesson job never delays a ten-minute timer that is ready to fire.
    NOTIFICATION_QUEUE_NAME: str = "notifications"

    # --- Primary education V2 (grades 3–6) ------------------------------------
    # All flags default off. Both the API and the worker read the same settings;
    # changing them requires a coordinated restart of both services.
    PRIMARY_V2_ENABLED: bool = False
    PRIMARY_V2_RELEASE: str = ""
    PRIMARY_V2_GRADES: str = ""
    PRIMARY_V2_USER_IDS: str = ""
    PRIMARY_V2_LEARNING_ENABLED: bool = False
    # Optional override for the isolated V2 output root (defaults to
    # ai/output/primary_v2 when empty). Never points at the V1 Chroma store.
    PRIMARY_V2_OUTPUT_ROOT: str = ""

    # --- activation / retention analytics (docs/plans/activation-retention) ---
    # Salt for the pseudonymous user key stored on analytics events. Changing it
    # breaks joins with history, so it is a constant in practice; kept here so a
    # deployment can rotate it deliberately rather than silently.
    ANALYTICS_PSEUDONYM_SALT: str = "pandrabot-activation-v1"
    # Documented test accounts excluded from the A1 funnel denominator, as a
    # comma-separated list of phone numbers. Admin accounts are excluded too.
    ANALYTICS_TEST_PHONES: str = ""
    # Shared secret for the internal read-only activation report endpoint.
    ANALYTICS_INTERNAL_TOKEN: str = ""

    # --- free credit policy v2 (activation-retention B1) ---------------------
    # Versioned and disable-able. The boundary instant is the UTC moment the new
    # policy starts: accounts created before it keep their balance, get no new
    # welcome gift, and start receiving the monthly 5 in the Jalali month after
    # the boundary month. New accounts get 10 on first verified login and the
    # monthly 5 from the Jalali month after first login.
    FREE_CREDIT_POLICY_ENABLED: bool = True
    FREE_CREDIT_POLICY_VERSION: str = "v2"
    FREE_CREDIT_POLICY_STARTED_AT: str = "2026-12-23T00:00:00+00:00"
    FREE_CREDIT_WELCOME: int = 10
    FREE_CREDIT_MONTHLY: int = 5
    # Free (non-purchased) bamboo ceiling: existing welcome/free_monthly lots
    # above this are capped, and monthly grants stop at it.
    FREE_CREDIT_CAP: int = 10
    # Batch size / pause for the catch-up job (resumable from the last cursor).
    FREE_CREDIT_BATCH_SIZE: int = 200
    FREE_CREDIT_INTERNAL_TOKEN: str = ""

    # --- campaign engine (activation-retention C1/C2/L1/L2/R1) ----------------
    # "simulated" never sends real SMS; empty/"none" makes SMS unavailable and
    # blocks activation of any campaign that has an SMS step.
    CAMPAIGN_SMS_PROVIDER: str = "simulated"
    CAMPAIGN_SMS_SIGNING_SECRET: str = "dev-campaign-sms-secret"
    # Cost estimate per SMS (rials) for the panel's report; 0 = unknown/no cost.
    CAMPAIGN_SMS_COST_RIALS: int = 0
    # Base URL for links inside message copy; empty falls back to PUBLIC_BASE_URL.
    CAMPAIGN_LINK_BASE_URL: str = ""
    # Global frequency cap shared by every campaign.
    CAMPAIGN_FREQ_WINDOW_DAYS: int = 30
    CAMPAIGN_FREQ_MAX: int = 3
    CAMPAIGN_FREQ_SPACING_HOURS: int = 72
    CAMPAIGN_INTERNAL_TOKEN: str = ""
    # Optional independent HTTP marketing SMS provider (never the OTP sender).
    CAMPAIGN_SMS_API_URL: str = ""
    CAMPAIGN_SMS_API_KEY: str = ""
    CAMPAIGN_SMS_SENDER: str = ""
    CAMPAIGN_SMS_TIMEOUT_SECONDS: int = 15

    @model_validator(mode="after")
    def _bazaar_aliases(self):
        """CAFEBAZAAR_* take precedence; BAZAAR_* is the legacy spelling."""
        if self.CAFEBAZAAR_PISHKHAN_API_SECRET:
            self.BAZAAR_API_SECRET = self.CAFEBAZAAR_PISHKHAN_API_SECRET
        if self.CAFEBAZAAR_PACKAGE_NAME:
            self.BAZAAR_PACKAGE_NAME = self.CAFEBAZAAR_PACKAGE_NAME
        if self.CAFEBAZAAR_DISCOUNT_KEY:
            self.BAZAAR_DISCOUNT_KEY = self.CAFEBAZAAR_DISCOUNT_KEY
        return self


settings = Settings()
