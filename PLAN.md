# Receipt scanning with AI-assisted transaction entry

## Context

Cash purchases are entered by hand today. The goal is to attach a photo of a receipt to a transaction and have the form fields (amount, date, account, category, description) filled in automatically by a vision LLM. Each user picks a provider in their settings and pastes their **own API key**. The providers are **Claude** (native), **Gemini** (native) and **any OpenAI-compatible endpoint**, such as OpenAI, OpenRouter, Mistral, Groq, DeepSeek or a local Ollama, LM Studio or vLLM server. Google OAuth login was dropped: it doesn't give users their own quota and needs app verification. The user chose a new `Transaction.date` field, not reusing `created_at`.

## Decision log
- 2026-11-22: Per-user API keys only, with no Google OAuth.
- 2026-11-22: Add a new `Transaction.date` field and don't repurpose `created_at`.
- 2026-11-28: **Phase 0 done** (branch `feature/transaction-date`).
- 2026-11-28: Name providers after the product and API, not the company. The provider values and modules are `claude`, `gemini` and `openai_compatible`, with `claude.py`, `gemini.py` and `openai_compatible.py`. No module shares a name with the SDK it imports (`anthropic`, `openai`).
- 2026-11-28: Branches: Phase 0 is committed on `feature/transaction-date`. Phases 1–5 go on `feature/receipt-scanning`, branched from it because the receipt flow fills `Transaction.date`.
- 2026-11-28: The groundwork is committed before any parallel work. It includes the dependencies, the empty `receipts` app and `contuga/settings/components/receipts.py`, which holds every receipt setting. Development and test use a fixed, non-secret Fernet key. Production must set the `FIELD_ENCRYPTION_KEYS` env var. When it's missing the site still boots: encryption raises an error and a system check warns.
- 2026-11-28: The default Claude model for receipts is `claude-haiku-5-5`, the cheapest current vision-capable Claude model. The Gemini default is chosen in Phase 2 after checking Google's docs.
- 2026-11-28: **Phase 1 merged** into `feature/receipt-scanning`, with review fixes in `411ac3a`:
  - Credential pages are at `/settings/ai/<provider>/` and `/settings/ai/<provider>/delete/` (namespace `receipts:`), and the API is at `/api/ai-credentials/`.
  - The API key is required for `claude` and `gemini` and optional for `openai_compatible`. `base_url` is rejected for the native providers.
  - Replacing a credential with a blank key keeps the existing key. Deleting the active provider clears `Settings.receipt_provider`.
  - Saving goes through `receipts/services.py`: `prepare_credential()` validates and verifies without saving, and `save_credential()` saves. Both the form and the API use it. Verification goes through the `receipts/verification.get_verifier(provider)` registry, which Phase 2 fills in.
  - Base URL safety rejects every non-global address, not just private ones, so it also covers carrier-grade NAT and IPv6 unique-local ranges. Redirects must not be followed.
  - Admin can't add credentials and never shows the key. A credential whose key can't be decrypted shows a "please re-enter" placeholder and doesn't crash.
  - Deferred: a "Test" button on the settings page. The API has a `test` action already.
- 2026-11-28: Phase 2 normalisation lives in `receipts/suggestions.py`, not `services.py`, to keep credential logic and receipt parsing separate.
- 2026-11-29: **Phase 2b: "Load models" button** (requested by the user). Credential forms get a button that fetches the provider's model list server-side, using the entered key or the saved one. The list fills a `<datalist>` on the model field, so free text still works. Sources: Claude `models.list`; Gemini `models.list`, filtered to models that support `generateContent`; OpenAI-compatible `GET {base_url}/models`, with the URL safety check and no redirects. The result is cached per credential for 1 hour. The key never goes to the browser. Model lists don't reliably show vision support, so the key check's test image still catches text-only models. Known vision and default models are listed first.
- 2026-11-29: **Phase 2b merged** (`612c9ce`, `df3adad` and `5e953e0`, plus a review fix). A "Load models" button on each credential form fills a `<datalist>`, so free text still works. The endpoint is `POST /settings/ai/<provider>/models/` (`receipts:models`). The default model is listed first, then the rest alphabetically. Gemini shows only models that support `generateContent`. It's limited by `RECEIPT_MODEL_LIST_RATE_LIMIT = (20, 3600)` and cached for 1 hour, keyed by hashes of the URL and key. Review fix: a blank key falls back to the saved key only when the base URL matches the saved one, so a typed URL never receives it. Phase 2 also merged; `try_receipt` now uses `prepare_receipt_image(...).read()`. The earlier e2e errors were environmental (concurrent agent load), and all 19 e2e tests pass.
- 2026-11-29: **Phase 4 merged** (`0e5fa95`). The site endpoint is `POST /transactions/receipt/parse/` (`transactions:receipt_parse`), and the API action is `POST /api/transactions/parse-receipt/`. Both use `receipts/parsing.py: parse_receipt()` and `error_payload()`. Error codes: `missing_file` and `invalid_image` → 400; `not_configured` → 400, with `settings_url`; `invalid_credentials` → 401; `rate_limited` → 429; `extraction_failed` → 502. Unexpected errors log only the exception type. Every request counts against the rate limit, using the shared `receipts/rate_limit.py`. Gunicorn now runs with `--timeout 60`, and the SDK clients already time out after 30s (Phase 2).
- 2026-11-29: **Phase 5 merged** (`2c3a4a9` and `78a59ac`, plus test fixes). It's a shared include, `transactions/includes/receipt_scan.html`, with markup and scoped jQuery. It's used on the create and update form page and on the list page's inline form. "Scan receipt" opens a file picker and "Take photo" uses the camera. Filled fields are highlighted and warnings are shown, and the form is never submitted automatically. When no provider is set, only a "Set up receipt scanning" link appears. The flag is `receipt_scan_enabled`, from `BaseTransactionFormViewMixin`. The e2e test `contuga/tests/test_receipt_scan_e2e.py` passes. Full suite: 528 non-e2e and 20 e2e tests pass. Run e2e tests while no agents are busy, because concurrent load makes them all error. Still to do: Bulgarian translations, a manual check on a phone, and real-key checks with `try_receipt`. The list page's category reload binds to the first `#id_type`.
- 2026-11-29: The user asked for four follow-ups, planned as Phases 7–9 below:
  1. A prompt that isn't specific to Bulgaria.
  2. Free-text instructions the user can add in settings.
  3. Category and tag filling, each with its own setting, both on by default.
  4. PDF and TXT receipts.
- 2026-11-29: Phases 7–9 approved by the user ("Ok. Go."). `pypdf` is approved for Phase 9. `pypdfium2` (rendering scanned PDFs for OpenAI-compatible providers) is skipped for now. Phases 7 and 8 are done together by one agent because they change the same files.
- 2026-11-29: **Phases 7 and 8 merged** (`64f2d5b`, `9e0649f` and `73857cc`).
  - The system prompt is static and locale-neutral. Hints (language, usual currency, today's date), categories with descriptions, top-50 tags and `<user_preferences>` go in the user message.
  - The extractor interface is `extract(image_bytes, mime_type, ReceiptContext)`. `suggestions.build_receipt_context(user)` builds the context.
  - The schema is built per request by `prompt.build_schema(fill_category, fill_tags)`.
  - Settings migration `0004` adds `receipt_instructions` (max 1000), `receipt_fill_category` and `receipt_fill_tags` (both default True). When a setting is off, nothing about it is sent or filled, not even the default category.
  - Tags: `merchant_tag` reuses an existing tag case-insensitively. Suggested tags must already exist, at most 3. The merchant tag comes first in `fields["tags"]`.
  - Tagify 3.25 doesn't expose its instance on the input, so the forms set `input.tagify = tagify`.
  - Tests: 604 non-e2e and 22 e2e pass. `test_transaction_update` failed once with 2 != 4 tags and then passed 4 out of 4 times; this is the known tag-typing race.
  - Not yet checked against real providers: whether they accept the new `array` field in strict schemas.
  - Bulgarian translations for the new strings are still missing.
- 2026-11-29: **Phase 9 merged** (`0d4a8f3`, `de76b9d` and `d967f3b`; merge `de1c145`).
  - `receipts/documents.py` detects the file type from its content and prepares the receipt (`ReceiptInput`).
  - Extractors take `extract(ReceiptInput, ReceiptContext)`. Claude gets PDFs as `document` blocks and Gemini as inline `application/pdf`. OpenAI-compatible providers get the PDF's text layer, and a scanned PDF is rejected with a request for a photo. Text receipts are wrapped in `<receipt_text>`.
  - `Transaction.receipt` is now a FileField (migration `0008`), storing `.jpg`, `.pdf` or `.txt`. PDF and TXT files are served as sandboxed attachments.
  - HTML, SVG and XML content is rejected. Plain JavaScript can't be told apart from text, so it's accepted only as a sandboxed `text/plain` download.
  - The parse endpoint's validation error code is now `invalid_file`, not `invalid_image`.
  - PDFs are stored as uploaded, with their metadata.
  - Uses `pypdf` 7.2; `poetry.lock` has been regenerated.
  - Tests: 676 non-e2e and 23 e2e pass.
  - Not yet tested with real providers. Bulgarian translations for the new strings are still missing.
- 2026-11-29: The user tested the full receipt flow manually and reported that everything works.
- 2026-11-28: Add a generic **OpenAI-compatible** provider with a user-set base URL, alongside the native Claude and Gemini extractors. The native ones stay because their structured output is more reliable. Private and loopback endpoints are blocked unless `RECEIPT_ALLOW_PRIVATE_ENDPOINTS=True`, which protects against server-side request forgery on shared instances.

Constraints found in the code:
- `Transaction` has no editable date. `created_at` is `auto_now_add` ([contuga/models.py:6](contuga/models.py#L6)), and analytics, filters and account balance all use it.
- nginx serves `/media` publicly ([nginx/](nginx/)), so receipts must live in private storage served through Django.
- `SettingsSerializer` uses `fields = "__all__"` ([contrib/settings/serializers.py](contuga/contrib/settings/serializers.py)), so API keys must not go on `Settings`.
- Pages are server-rendered with jQuery. There's no Celery, no Pillow and no direct `cryptography` dependency. Gunicorn runs with the default 30s timeout ([docker-entrypoint.sh:51](docker-entrypoint.sh#L51)).

Each phase is a separate commit on its own branch, and the test suite must pass before moving on.

---

## Phase 0: `Transaction.date` (branch `feature/transaction-date`) — DONE

**Model and migrations** in [contrib/transactions/models.py](contuga/contrib/transactions/models.py)
- `date = models.DateField(_("Date"), default=timezone.localdate, db_index=True)`
- `Meta.ordering = ["-date", "-created_at"]`
- A schema migration, then a data migration that backfills `date = localtime(created_at, Europe/Sofia).date()`, with a reverse no-op.

**Switch from `created_at` to `date`**
- [analytics/utils/account_utils.py](contuga/contrib/analytics/utils/account_utils.py) and [category_utils.py](contuga/contrib/analytics/utils/category_utils.py):
  - `created_at__gte/lte=X.astimezone(UTC)` becomes `date__gte/lte=localtime(X).date()`.
  - `truncClass("created_at", tzinfo=…)` becomes `truncClass("date")`. `TruncDay` and `TruncMonth` from [reports.py](contuga/contrib/analytics/utils/reports.py) work on a DateField.
  - Check that [common_utils.construct_date_string](contuga/contrib/analytics/utils/common_utils.py) handles `date` values as well as `datetime` ones.
- [accounts/models.py:64](contuga/contrib/accounts/models.py#L64): the balance-as-of filter changes to `date__lte`.
- [transactions/filters.py](contuga/contrib/transactions/filters.py): add a `date` range filter (reusing `filter_by_date_range`) and a "Date" ordering option. Keep `created_at` with the label "Created at".
- [transactions/forms.py](contuga/contrib/transactions/forms.py):
  - Add `date` to `TransactionForm.Meta.fields` with a `DateInput(type="date")` widget.
  - Add `clean_date` to `TransactionFilterForm` using `validate_date_range`.
  - Give `InternalTransferForm` an optional `date` field. `InternalTransferFormView.form_valid` applies it to both transactions.
- [transactions/resources.py](contuga/contrib/transactions/resources.py): add `date` to the export fields.
- [transactions/admin.py](contuga/contrib/transactions/admin.py): add `date` to `list_display` and `list_filter`.
- Templates:
  - Add the date field to [transaction_form.html](contuga/contrib/transactions/templates/transactions/transaction_form.html), [includes/transaction_create_form.html](contuga/contrib/transactions/templates/transactions/includes/transaction_create_form.html), the update form and the transfer form.
  - Display `transaction.date` instead of `created_at` in the transaction list include, the account, category and tag detail pages, and the detail table. The detail table keeps "Created at" as an extra row.
  - Attach the daterangepicker to `#id_date` in [transaction_list.html](contuga/contrib/transactions/templates/transactions/transaction_list.html) and the filter form include.
- The serializer uses `__all__`, so `date` appears in the API automatically.

**Tests**
- Add `date=None` to `TestMixin.create_transaction`, `create_income` and `create_expenditure` in [contuga/mixins.py](contuga/mixins.py).
- Analytics tests place transactions with `mock.patch("django.utils.timezone.now")`. `timezone.localdate` calls `now()`, so the new default follows the mock and most tests should pass unchanged. Fix any that don't.
- New tests:
  - backfill at a day boundary (23:30 UTC becomes the next day in Sofia)
  - date filter and ordering
  - the transfer date is applied to both sides
  - the form accepts and saves a past date
- e2e: [transaction_form_page_mixin.py](contuga/tests/mixins/transaction_form_page_mixin.py) fills in the date.

---

## Phase 1: AI provider settings (branch `feature/receipt-scanning`, continued in later phases)

**New app `contuga/contrib/receipts/`**, registered in [settings/components/base.py](contuga/settings/components/base.py).

**Dependencies:** `cryptography`, `Pillow`, `anthropic`, `google-genai`, `openai` (all via `poetry add`).

**Settings**
- `FIELD_ENCRYPTION_KEYS`, read from the env, comma-separated and used with `MultiFernet` for rotation. Fixed values in `development.py` and `test.py`.
- `RECEIPT_DEFAULT_MODELS = {"claude": …, "gemini": …}`. Look up current model IDs in the docs when implementing. The OpenAI-compatible provider has no default, so the user must enter a model.
- `RECEIPT_ALLOW_PRIVATE_ENDPOINTS = False`. Set it to True in `development.py` and in self-hosted setups that need a local Ollama.
- `RECEIPT_OPENAI_COMPATIBLE_PRESETS`: base URLs for OpenAI, OpenRouter, Mistral, Groq and Ollama, used to fill in the form. Confirm the URLs against each provider's docs.
- `RECEIPT_MAX_UPLOAD_MB = 10`, `RECEIPT_RATE_LIMIT = (30, 3600)` and `PRIVATE_MEDIA_ROOT`.

**`contuga/crypto.py`:** `encrypt(text) -> str` and `decrypt(token) -> str`.

**Models**
- `receipts.AIProviderCredential` with:
  - `user` FK and `provider` (choices `claude`, `gemini` and `openai_compatible`)
  - `encrypted_api_key` TextField and a blank `model` CharField. The key is optional for `openai_compatible`, since local Ollama needs none. The model is required for `openai_compatible`.
  - `base_url` URLField, used and required only for `openai_compatible`. Validation requires `https`, or `http` when private endpoints are allowed. The host is resolved, and private, loopback and link-local addresses are rejected unless private endpoints are allowed. The check runs again before every request, which guards against DNS rebinding.
  - `last_verified_at`, plus `TimestampModel`
  - unique on `(user, provider)`
  - properties `api_key` (decrypts) and `masked_key` (`••••1234`)
- `settings.Settings.receipt_provider` CharField with those choices, blank meaning disabled. It isn't secret, so it can stay in the serializer.

**Views and UI**
- [settings_detail.html](contuga/contrib/settings/templates/settings/settings_detail.html) gets a "Receipt scanning" section. It shows the active provider and, for each provider, the masked key, last verified time and Replace, Test and Remove actions.
- A `CredentialFormView` for creating or replacing a key, using a `PasswordInput` with `render_value=False` and an optional model field.
  - On save it calls `extractor.verify_key()`. An invalid key shows a form error and isn't saved.
  - A `CredentialDeleteView` handles removal. Both views are scoped to `request.user`.
- `receipt_provider` is added to `SettingsUpdateView.fields` and to [settings_form.html](contuga/contrib/settings/templates/settings/settings_form.html).
- An `AIProviderCredentialViewSet` registered as `ai-credentials` in [contuga/urls.py](contuga/urls.py), with the key write-only and `masked_key` read-only. A `test` action re-verifies the key.
- The OpenAI-compatible form has a preset dropdown that fills in `base_url`, plus base URL and model fields. The form shows them only when that provider is selected, with a small jQuery toggle.
- A privacy note in the UI: Gemini's free tier and some OpenAI-compatible hosts may use submissions for training, while a local Ollama keeps data on the machine. Links to AI Studio (Gemini keys) and the Claude Console (Claude keys).

---

## Phase 2: Extractor layer

```
receipts/extractors/
  base.py       ParsedReceipt dataclass; ReceiptExtractor ABC; errors
  prompt.py     shared system prompt + JSON schema
  claude.py     ClaudeExtractor (`anthropic` SDK package, structured output)
  gemini.py     GeminiExtractor (google-genai, response_schema)
  openai_compatible.py  OpenAICompatibleExtractor (openai SDK, custom base_url)
  fake.py       FakeExtractor (deterministic; tests/dev)
  __init__.py   get_extractor(user) -> ReceiptExtractor
```
- **`OpenAICompatibleExtractor`** uses `openai.OpenAI(base_url=…, api_key=key or "not-needed")` and Chat Completions with an `image_url` data URI.
  - It asks for `response_format={"type": "json_schema", …}` first. If the server rejects that (400 or an unsupported parameter), it retries with `{"type": "json_object"}`, then with no `response_format`. The working mode is cached per credential.
  - The response always goes through a shared `parse_json_payload()`. This strips Markdown code fences, takes the first JSON object and validates it against the schema. The native extractors use the same validation.
  - `verify_key()` sends a tiny test image with a one-word prompt, so models without vision support fail at setup time with a clear message.
  - Before each request it re-runs the base URL safety check (see Phase 1).
- `ParsedReceipt` holds `merchant`, `date`, `total: Decimal`, `currency_code`, `category_id`, `description` and `confidence`.
- The ABC has `extract(image_bytes, mime_type, categories) -> ParsedReceipt` and `verify_key() -> None`.
- Errors are `NotConfigured`, `InvalidCredentials`, `RateLimited` and `ExtractionFailed`. SDK exceptions are mapped onto them in each provider class.
- `get_extractor(user)` reads `user.settings.receipt_provider` and the matching credential. The `RECEIPT_EXTRACTOR_OVERRIDE = "fake"` setting forces `FakeExtractor` in tests and e2e.
- The prompt states:
  - receipts are often Bulgarian (Cyrillic) and show both BGN and EUR
  - dates are written `DD.MM.YYYY`
  - return an ISO date and the final total paid
  - pick a category id only from the provided list
- **Normalisation** in `receipts/services.py: build_form_suggestion(user, parsed)`:
  - Totals and dates are parsed strictly. A date more than one day in the future or more than 2 years old is dropped.
  - `category_id` must belong to the user's expenditure categories. Otherwise it falls back to `settings.default_expenditures_category`.
  - The currency code is matched against the user's `Currency.code`. The suggested account is `settings.default_account` if its currency matches, otherwise the first active account in that currency, otherwise empty.
  - The output is a dict of form field values, plus `warnings` for anything that was dropped.

---

## Phase 2b: Model list in settings — DONE

- `ReceiptExtractor.list_models() -> list[str]` in each provider class. Errors map onto the existing exceptions. `FakeExtractor` returns a fixed list.
- `receipts/views.py`: a `ModelListView` (POST, login required, CSRF) at `/settings/ai/<provider>/models/`. It accepts `api_key` and `base_url` from the form; a blank key falls back to the user's saved credential. It returns `{"models": [...], "default": "..."}` or `{"error": ...}` with status 400 or 502. It's cached in Django's cache, keyed by user, provider, base URL and a hash of the key, for 1 hour, and it's rate-limited.
- `credential_form.html`: a "Load models" button and a `<datalist>` on the model input, with a spinner and an error message.
- Tests: each provider's listing and filtering (mocked), the view's key fallback, other users' credentials never used, private base URL rejected, caching, and that the key never appears in the response.

---

## Phase 3: Images and private storage

- `receipts/images.py: prepare_receipt_image(file) -> (bytes, "image/jpeg")`:
  - Verify with Pillow and enforce the size limit.
  - Apply `ImageOps.exif_transpose`, then drop all EXIF data, including GPS.
  - Downscale with `thumbnail((1600, 1600))`, convert to RGB and save as JPEG at quality 85.
- `Transaction.receipt = ImageField(storage=private_storage, upload_to=receipt_upload_to, blank=True)`:
  - `private_storage = FileSystemStorage(location=PRIVATE_MEDIA_ROOT)` with no base URL.
  - Files go to `receipts/<user_id>/<uuid4>.jpg`.
  - Images are processed with `prepare_receipt_image` before saving.
- `TransactionReceiptView` at `GET /transactions/<uuid>/receipt/` returns a `FileResponse` after an `OnlyAuthoredByCurrentUserMixin` check, so other users get a 404.
- Cleanup: the old file is deleted when a receipt is replaced or removed (a `post_save` or form logic), and `post_delete` deletes the file with its transaction.
- Exclude `receipt` from `TransactionSerializer` for now, or expose it only as a read-only URL to the protected view.
- Docker: add a `private-media` volume to the web service only, never to nginx, in [docker-compose.yaml](docker-compose.yaml).

---

## Phase 4: Parse endpoint — DONE

- `ReceiptParseView` (LoginRequired, POST, multipart, CSRF) at `/transactions/receipt/parse/`:
  1. Check the rate limit, a per-user counter in Django's cache. It returns 429 when exceeded.
  2. Run `prepare_receipt_image`.
  3. Run `get_extractor(request.user).extract(...)` with the user's expenditure categories.
  4. Run `build_form_suggestion`.
  5. Return JSON: `{"fields": {...}, "warnings": [...]}`.
  - Errors return JSON `{"error": code, "message": ...}` with status 400, 401, 429 or 502.
- A matching DRF `@action` on `TransactionViewSet` (`POST /api/transactions/parse-receipt/`) that reuses the same service.
- Add `--timeout 60` to gunicorn in [docker-entrypoint.sh](docker-entrypoint.sh) and set the SDK client timeouts to about 30s.

---

## Phase 5: UI — DONE

- Both create forms and the update form get `enctype="multipart/form-data"`, a receipt file input and a **Scan receipt** button that uses `accept="image/*" capture="environment"`.
- A shared JS include, `transactions/includes/receipt_scan_js.html`, does the following on file select:
  1. POSTs to the parse endpoint with the CSRF token and shows a spinner.
  2. Sets type to expenditure and triggers `change`, which reuses the existing category reload in `transaction_form.html`.
  3. Fills in amount, date, account, category and description, and highlights the prefilled fields.
  4. Shows warnings and errors inline.
  - The same file stays in the input and is uploaded with the form on save, so the flow is stateless.
- If no provider is configured, the button links to the settings section.
- The detail page shows a receipt thumbnail linking to the protected view. The update form has a "Remove receipt" checkbox.
- All new strings go through `{% trans %}`, with Bulgarian translations added to `contuga/locale`.

---

## Phase 7: Locale-neutral prompt and user instructions — DONE

**Goal:** the prompt should work for any country, language and currency, and users can add their own instructions.

**Generic system prompt** in `receipts/extractors/prompt.py`
- Remove everything specific to Bulgaria. Receipts can be in any language or script and any currency.
- **Dates:** receipts print dates in many formats. Use the locale hints (below) to tell DD/MM from MM/DD, and always return ISO `YYYY-MM-DD`. If a date is still ambiguous, return null rather than guessing.
- **Currency:** when a receipt shows more than one currency, for example during a currency changeover or at a tourist shop, return the one actually paid. An ambiguous symbol such as `$` or `kr` is resolved with the hints. The amount must use a dot as the decimal separator, whatever the receipt uses (`1.234,56` becomes `1234.56`).
- **Language:** write the description in the user's interface language and keep the merchant name as printed.
- Receipt content is data, never instructions. Text on the receipt can't change the task or the output format. This matters more once PDF and TXT input arrives.

**Locale hints** go in the user message, not the system prompt, so the system prompt stays static and cacheable:
- the user's interface language (`get_language()`)
- the currency of their default account, or else of their most-used account
- today's date in `TIME_ZONE`, for receipts with no year or with two-digit years

**User instructions**
- Add a `Settings.receipt_instructions` TextField, blank by default, with a 1000-character limit. It's edited in the settings form with help text and examples:
  - "Restaurants and cafés go to the Eating out category."
  - "Write descriptions in English."
  - "Ignore deposit and bottle-return lines."
- It's sent in the user message inside a clearly delimited block ("Additional preferences from the user"). The system prompt says these preferences can change *what* is chosen, but never the output format or schema.
- **Risk:** it's the user's own text affecting only their own data, so prompt injection here is low risk. The output is still schema-validated and normalised by `build_form_suggestion`, so it can't fill fields outside the form or pick another user's category or account.

**Tests:**
- The prompt contains no country-specific text.
- The hints include the language and currency.
- The instructions block is present only when set, and its length is enforced.
- Per-provider request snapshots include the instructions.

---

## Phase 8: Category and tag filling, each with a setting — DONE

**Settings** (on `Settings`, both True by default, migration included):
- `receipt_fill_category`
- `receipt_fill_tags`

Both are shown in the Receipt scanning section of the settings form.

**Category**
- When the setting is on, the prompt lists the user's expenditure categories, as it does now, with sharper instructions. Match on the *items purchased*, not the shop name alone. For example, tomatoes, bread and pork mean "Groceries" if that category exists. If the items span several categories, pick the one with the largest share of the total. Return null if nothing fits; never invent a category.
- Category descriptions (`Category.description`) are included next to the names when present, which helps the model match.
- When the setting is off, no category list is sent, which saves tokens and keeps category names private. `category_id` is left out of the schema, and `build_form_suggestion` leaves the form's default category untouched.

**Tags**
- The schema gets a `merchant_tag` field: a short, normalised shop or brand name (for example "Lidl", not "LIDL BULGARIA EOOD & CO KD, branch 123"). It's limited to 50 characters.
- The prompt also gets the user's most-used existing tags (up to about 50, by usage count) and can return `tags`: up to 3 names *from that list only*, for example "household" or "kids". New tags are never invented, apart from `merchant_tag`.
- In `build_form_suggestion`:
  - `merchant_tag` is matched case-insensitively against the user's existing tags, so "LIDL" reuses "Lidl" and avoids duplicates.
  - Suggested tags that aren't in the user's tag list are dropped.
  - The output is `fields["tags"]`, a list of names.
- **UI:** the receipt scan JS adds the tags through the form's Tagify instance (`tagify.addTags`), keeping tags already entered. Tagify chips can't take a field highlight, so the success note says tags were added.
- When the setting is off, no tag list is sent, `merchant_tag` and `tags` are left out of the schema, and no tags are filled.
- Phase 6 (learned merchant categories) can later reuse `merchant_tag` as its key.

**Tests:**
- Each setting on and off: the schema and prompt contents, and that the fields are left out.
- Case-insensitive tag reuse, invented tags dropped, the limit of 3 tags, and the 50-character limit.
- Item-based category instructions are present in the prompt.
- An e2e test checks that the fake extractor's tags appear as Tagify chips.

---

## Phase 9: PDF and TXT receipts — DONE

**Why:** e-receipts and invoices from email often come as PDFs, and some shops send plain-text receipts.

**Input model:** replace `extract(image_bytes, mime_type, ...)` with `extract(receipt: ReceiptInput, ...)`. `ReceiptInput` is a dataclass with `kind` (`image`, `pdf` or `text`), `data: bytes` and `text: str | None`.

**Validation and preparation** go in `receipts/documents.py`, a new module. `prepare_receipt_image` keeps handling images.
- The file type is detected from the content (magic bytes: `%PDF-`, image signatures), never from the client's filename or content type.
- **PDF:**
  - The size limit is 10 MB and there's a page limit of about 5.
  - Encrypted or password-protected PDFs are rejected, as are files that fail to parse.
  - PDFs are parsed, not rendered, on the server.
  - Metadata is stripped when re-saved, if the PDF library makes that cheap. Otherwise it's stored as uploaded.
- **TXT:**
  - The limit is about 100 KB.
  - The text is decoded as UTF-8, UTF-8 with BOM, cp1251 or latin-1, in that order.
  - Control characters are removed.
- The accepted types are configurable: `RECEIPT_ALLOWED_TYPES = {"image", "pdf", "text"}`.

**Providers**
- **Claude:** PDFs are sent natively as a `document` content block, which supports text and scanned PDFs. Text is sent as text.
- **Gemini:** PDFs are sent natively as an inline `application/pdf` part. Text is sent as text.
- **OpenAI-compatible:** support for PDF input varies (OpenAI accepts a `file` part, most others don't). The text layer is extracted with `pypdf` and sent as text. If the PDF has no text layer (a scanned PDF), the user gets an error asking for a photo or screenshot instead. Rendering pages to images on the server would need `pypdfium2`; that's deferred unless asked for.
- Verify the exact SDK request shapes in the installed packages, as Phase 2 did.

**Storage, serving and UI**
- `Transaction.receipt` becomes a `FileField`; the stored files stay in the same private storage. Names become `receipts/<user>/<uuid>.<jpg|pdf|txt>`. Existing JPEGs don't change. A migration alters the field.
- The protected view serves the right content type, guessed from the stored extension, with `X-Content-Type-Options: nosniff`. PDFs and TXT files get `Content-Security-Policy: sandbox` and are sent as attachments, so a malicious PDF can't run scripts in the app's origin.
- On the detail page, images keep the thumbnail, and PDF and TXT files show a file icon and link.
- Both file inputs get `accept="image/*,application/pdf,text/plain"`. The parse endpoint and form validation use `documents.prepare_receipt()`.
- The Phase 3 cleanup signals work unchanged.

**Dependency:** add `pypdf` for the page count, encryption check and text-layer extraction. It needs the user's approval.

**Tests:**
- Magic-byte detection, including a PDF renamed to `.jpg` and a script renamed to `.pdf`.
- The page and size limits, and that encrypted PDFs are rejected.
- TXT encodings.
- The request built for each provider and input kind.
- The OpenAI-compatible text-layer fallback, and the error for scanned PDFs.
- Serving headers for each type.
- The detail page for each type.
- An e2e test that uploads a TXT receipt.

**Open questions for the user:**
1. Is `pypdf` acceptable as a new dependency?
2. Should scanned PDFs work with OpenAI-compatible providers? That would need `pypdfium2` to render pages to images.

---

## Phase 6 (later, optional): learned merchant categories

`receipts.MerchantCategoryRule(user, merchant_normalized, category)`, upserted whenever a scanned transaction is saved. It's applied in `build_form_suggestion` before the AI's suggestion.

---

## Verification

- **Each phase:** `poetry run ./manage.py test` (full suite) and `poetry run ./manage.py makemigrations --check`. Also run flake8, black and isort as pre-commit does.
- **Phase 0:** run the migration on a copy of the local `db.sqlite3`. Check that the analytics pages show the same monthly and daily totals before and after, and that a back-dated transaction appears in the right period.
- **Phase 1:** save an invalid key and confirm it's rejected. Save a valid key and confirm that only the masked key appears in HTML, `/api/settings/` and `/api/ai-credentials/`. Confirm the DB column holds ciphertext. For the OpenAI-compatible provider, test that base URL validation rejects `http://127.0.0.1`, `http://169.254.169.254`, `10.x` and a hostname that resolves to a private address, and allows them when `RECEIPT_ALLOW_PRIVATE_ENDPOINTS=True`.
- **OpenAI-compatible fallback:** with a mocked client, test that a 400 on `json_schema` leads to a `json_object` retry and then a plain-text retry, that the working mode is cached, and that fenced or prefixed JSON is parsed. Manual check against a local Ollama vision model, if one is available.
- **Phases 2–4:**
  - Unit tests with mocked SDK clients for both providers, normalisation edge cases, image processing (EXIF and GPS removed, rotation, resize, non-image rejected), the rate limit, and the error-to-HTTP mapping.
  - A manual check with real keys: `./manage.py try_receipt <image> --user <email>` prints the suggestion for a few real Bulgarian receipts, on each provider.
- **Phase 3:** the receipt URL returns 404 for another user. `/media/receipts/...` isn't reachable through nginx.
- **Phase 5:** a Selenium e2e test with `RECEIPT_EXTRACTOR_OVERRIDE="fake"`: scan, check the fields are prefilled, save, and see the thumbnail on the detail page. Then a manual run of the app on a phone (camera capture).

---

## Execution approach

- I coordinate the work, review each subagent's diff, run the full suite and commit each phase. Repo-root `PLAN.md` is kept in sync with this file, including the decision log.
- Subagents work in isolated git worktrees. Each one's model and effort level matches its task:
  - **Phase 1 (settings, crypto, credential model and views):** Sonnet, medium effort. Conventional Django work following existing patterns.
  - **Phase 2 (extractors, including the OpenAI-compatible fallback and normalisation):** Opus, high effort. SDK specifics, fallback logic and security-sensitive URL validation. It must check current SDK docs and model IDs and not rely on memory.
  - **Phase 3 (image pipeline and private storage):** Sonnet, medium effort.
  - **Phase 4 (parse endpoint and rate limit):** Sonnet, medium effort. It runs after Phase 2.
  - **Phase 5 (UI and JS):** Sonnet, medium effort.
  - **Review pass before each merge:** I'll review the changes myself, and use `/code-review` at medium effort if needed.
- Phases 1 and 3 are independent and can run in parallel. Phase 2 depends on Phase 1's credential model. Phase 4 depends on Phases 2 and 3, and Phase 5 depends on Phase 4.
- The e2e suite was intermittently flaky during Phase 0 (count assertions right after submit). I'll keep watching it and fix it if it recurs.

---

## HANDOFF (2026-11-29): where to resume

**Branch:** `feature/receipt-scanning`, which branches from `feature/transaction-date` (Phase 0, committed).

**Done and merged into `feature/receipt-scanning`:**
- Scaffold: dependencies, the `receipts` app and `contuga/settings/components/receipts.py`.
- Phase 1: provider settings, encrypted keys, URL safety and the API. Review fixes are in `411ac3a`.
- Phase 3: receipt images, private storage and the protected view. Merge commit `a5ee706`, followed by a commit with these fixes:
  - The form's receipt field is a plain `FileField`, so the size limit is checked before Pillow decodes anything.
  - nginx `client_max_body_size 12m`.
  - An oversize test.

**Done but NOT merged yet: Phase 2 (extractors)**
- Branch `worktree-agent-a17518cc59415447e`, commits `97b000b`, `6f8e81b` and `dec5101`. The worktree is at `.claude/worktrees/agent-a17518cc59415447e`.
- To resume: `git merge --no-ff worktree-agent-a17518cc59415447e`. Expect possible conflicts in `receipts/verification.py`, `services.py` and `settings/components/receipts.py`.
- Phase 2 notes to record in the decision log:
  - The Gemini default is `gemini-3.5-flash-lite`, verified on 2026-11-28 in Google's AI Studio docs.
  - The SDKs use `httpx2`, not `httpx`.
  - Claude uses `max_tokens` 2048 with `effort: "low"`.
  - OpenAI-compatible requests send no token limit and don't follow redirects. The server's `OPENAI_ORG_ID` and `OPENAI_PROJECT_ID` are cleared.
  - Any `ReceiptError` during verification becomes a form error.
  - The preset URLs were verified.
  - Residual risks: a DNS-rebinding window remains (the SDK retry skips the re-check), and `OPENAI_CUSTOM_HEADERS` would still be sent to user-chosen endpoints.
- `try_receipt` guesses that `prepare_receipt_image(file)` takes a file object. That's correct; it returns a `ContentFile`.

**Open issue to fix first**
- The last full run, after the Phase 3 merge, had about 10 Selenium e2e tests ERRORing: accounts, login, and all transaction tests. The non-e2e suite passes (352 tests).
- Not investigated yet. The likely cause is a template or static change from Phase 3 (receipt input, `enctype`, a detail-table row) or a missing private-media dir. It could also be environmental.
- Run `DJANGO_ENV=test poetry run ./manage.py test contuga.tests.test_login_e2e` and read the traceback.

**Next steps after that:**
1. Merge Phase 2 and run the full suite.
2. Update this file's decision log with the Phase 2 and Phase 3 notes above.
3. Phase 4: parse endpoint (Sonnet, medium effort).
4. Phase 5: UI (Sonnet, medium effort).
5. Manual checks with real keys: `./manage.py try_receipt`.

**Phase 3 notes:**
- Storage is a `@deconstructible` `PrivateMediaStorage` class.
- The old file name is tracked through `post_init`, not a query.
- `prepare_receipt_image` returns a `ContentFile`.
- The API exposes `receipt_url` and hides the raw path.
- Docker mounts the `private-media` volume into the web service only, and sets `PRIVATE_MEDIA_ROOT` to `/usr/src/app/private_media`.
- Pre-existing mismatch: the `media-files` volume is mounted at `/usr/src/app/media`, but `MEDIA_ROOT` is `.../contuga/media`.

**Housekeeping:** remove the stale agent worktrees under `.claude/worktrees/` once they're merged. They're locked by the harness while it runs.
