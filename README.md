# contuga-web

Contuga is a self-hosted web app for personal finances. It keeps track of income, spending, budgets and investments in any number of accounts and currencies, imports bank statements, reads receipts with AI, and has a REST API. It's available in English and Bulgarian.

It's built with Django 5.2, Django REST Framework, Bootstrap 5 and Chart.js, and licensed under the [GPL-3.0](LICENSE).

- [Features](#features)
- [Setup](#setup)
- [Configuration](#configuration)
- [Scheduled jobs](#scheduled-jobs)
- [Running using Docker](#running-using-docker)
- [Development](#development)

## Features

### Dashboard

The page after login answers "how am I doing this month":

- Income, expenditures, net and savings rate for the month so far, compared with the same days of last month.
- Net worth, with a six-month trend when a base currency is set.
- A forecast of each currency's balance at the end of the month, from the recurring payments still due and the usual daily spending, with a warning if it's heading below zero. Income still to come isn't counted.
- Progress of the budgets, and which ones are on course to be overspent.
- Progress of the savings goals.
- Recurring payments due in the next 7 days, and the latest transactions.

### Transactions

- Income and expenditures with an amount, account, category, tags, description, date and an attached receipt.
- Transfers between the user's own accounts, with an exchange rate when the currencies differ. They don't count as income or spending.
- Filters by type, account, category, tags, dates, amount and description, with totals per currency for what is found.
- Search in the descriptions, above the list.
- Repeating a transaction, which opens the form filled in from an earlier one.
- Changing the category of several transactions at once, or adding tags to them.
- Export of the filtered list to CSV.

### Accounts, categories and tags

- Any number of accounts, each in its own currency, with a balance calculated from its transactions. Closed accounts can be deactivated, which leaves them out of the statistics.
- Categories for income, expenditures or both. New users start with a few common ones.
- Tags, created while typing them in a transaction.
- A default account, and default categories for income and expenditures.

### Category rules

Rules choose a category, and optionally tags, from a transaction's description.

- They match text that contains, starts with or equals a pattern, and can be limited to a transaction type, an account or a range of amounts.
- They can be reordered, switched off and tried out on a sample description.
- They make suggestions while a transaction is entered and when a statement is imported. They can also be applied to existing transactions, after a preview of the changes.
- Contuga learns a rule from the category saved for each scanned receipt. The user's own rules win over learned ones.

### Bank statement import

- Reads CSV files of up to 2 MB and 10,000 rows. The encoding (UTF-8 or Windows-1251), delimiter, columns, and date and number formats are detected, and the columns can also be set by hand. Revolut's format is recognised, and each account's settings are remembered for the next statement.
- A preview shows every row before anything is saved. Rows that were already imported are left out, ones that look like they were entered by hand are pointed out, and probable transfers between the user's accounts can be linked.
- Rows get categories from the category rules, and the whole import can get a tag.
- An import can be undone within 30 days. The file itself is never stored.

### Receipt scanning

A photo, PDF or text file of a receipt fills in the transaction form: amount, date, account, category, description and tags. The user checks the values before saving, and warnings point out what couldn't be read. If the scan fails, the error's details explain why and what to do.

- Works with the user's own API key for Claude, Gemini or any OpenAI-compatible service, such as OpenAI, OpenRouter, Mistral, Groq or a local Ollama.
- The provider gets the receipt, the user's usual currency and own instructions, and, unless switched off in Settings, the names and descriptions of expenditure categories and the names of the most-used tags.
- Photos are resized and stripped of metadata, including the location. Receipts are stored privately and shown only to their owner.
- Files can be up to 10 MB, PDFs up to 5 pages and text files up to 100 KB.

### Budgets

- A monthly amount per category and currency, shown as on track, nearly spent (from 80%) or over.
- The last six months of each budget.

### Savings goals

- An amount to save up in an account, optionally by a date. The account's balance is the progress, so each account can have one goal.
- With a date, how much to put aside each month to get there in time.

### Statistics

The filters choose a period, reported by days or months, and each period is compared with the one right before it.

| Tab                  | Shows                                                                                                          |
| -------------------- | -------------------------------------------------------------------------------------------------------------- |
| Overview             | Income, expenditures, net and savings rate per currency and in the base currency, net worth over time, budgets |
| Spending             | Expenditures by category, by category over time, and by tag                                                    |
| Accounts             | Balances and reports per account, or for a chosen category                                                     |
| Largest expenditures | The ten largest in each currency, with CSV export                                                              |
| Recurring            | Weekly, monthly, quarterly and yearly payments found automatically, with CSV export                            |
| Ask                  | Answers to questions, as charts, tables and text                                                               |

Two features use the AI provider set up for receipts. Both are off until "AI in statistics" is turned on in Settings:

- **Ask** answers questions such as "Compare my spending by category with last year". The provider gets the question and the names of the user's categories, tags and accounts, and answers with a description of an analysis; Contuga checks it and calculates the figures itself. The provider then gets the totals to put them into words, and a text with numbers that aren't among them is left out.
- **Period summaries** describe a period in words, from its totals and the names of its largest categories.

Single transactions and their descriptions are never sent for either.

### Currencies and exchange rates

- Each user has their own currencies, and can choose a base currency that totals and net worth are converted into.
- Exchange rates come only from the Bulgarian National Bank, also for past dates. All users share one copy, which they can see but not add to, edit or delete.
- The `fetch_exchange_rates` [job](#scheduled-jobs) saves every currency BNB lists. The rates on any date can be seen against any of them, and a chart compares how up to eight currencies changed against another one over a period. Rates between two currencies other than the euro are calculated through it.

### Investments

- **Trading 212**, connected with a read-only API key: trades, holdings, dividends, interest, deposits, withdrawals and fees. Trades are booked in the chosen accounts, and the other cash movements are offered as an import to review.
- **eToro**, connected with a public API key and a user key that only read: positions, dividends, and a year of past daily values. Each position opened is a buy and each close a sale, in USD. Dividends are booked when their position closes, since eToro reports them per position. eToro's API has no deposits or withdrawals, so those are recorded as transfers.
- **Manual portfolios** for anything without an API, such as bonds: trades, payments and current prices are entered by hand.

Each portfolio shows its holdings, value over time, realised and unrealised results, and income. Holdings count towards net worth, and trades count as neither income nor spending.

The investment analytics can be filtered by period, portfolio, instrument, sector, tag, and whether an instrument is still held:

- Trades: bought and sold amounts, results and fees.
- Income: dividends and interest.
- Allocation: by instrument and by sector. The AI provider can suggest missing sectors from the names, tickers and ISINs alone.
- Sales and payments reports: converted with each day's exchange rate, with the tax due at the rates set in Settings, and exported to CSV for a tax return.

### Reminders

A notice appears under the bell when a budget is nearly spent or over, and in the 3 days before a recurring payment is due. Users can also get them by email, in a language they choose, with an unsubscribe link.

### Appearance

- Light and dark modes. The device's setting is followed until one is chosen.

### Users and security

- Registration with email activation and reCAPTCHA, and password change and reset.
- Users see only their own data, in the pages and in the API.
- API keys for AI providers and brokers are encrypted in the database.
- AI requests, imports and connecting a broker are rate limited per user.
- CSV exports are safe from formula injection.
- Administrators manage data and the translated content of the home page under `/admin/`.

### REST API

The API covers transactions, accounts, categories, category rules, tags, currencies, budgets, imports, statistics, settings and AI credentials, and gives read-only access to exchange rates and investments. Its paths start with the language, such as `/en/api/`:

- `/en/api/docs/` has interactive documentation, and `/en/api/schema/` the OpenAPI schema.
- `POST /en/api/users/` with `email` and `password` registers an account. It can be used once the link sent to the email is opened and confirmed. Each IP address can try 10 times an hour.
- `POST /en/api/token/` with `username` (the email) and `password` returns a token, to be sent as `Authorization: Token <token>`. Browser sessions work too.

## Setup

### Prerequisites

1. [**Python**](https://www.python.org/) 3.12.
1. [**Poetry**](https://python-poetry.org/) - Used for installing and managing backend dependencies.
1. [**NodeJS**](https://nodejs.org/) with NPM - Used for installing frontend dependencies. The latest LTS version is recommended.
1. [**SassC**](https://github.com/sass/sassc) - Compiles the Sass code to CSS. On Debian-based Linux distributions, install it with `sudo apt install sassc`.
1. [**gettext**](https://www.gnu.org/software/gettext/) - Compiles the translations. On Debian-based Linux distributions, install it with `sudo apt install gettext`.

Production also needs `cssmin` and `uglify-js` to build the static files, as in the [Dockerfile](Dockerfile).

### Installation steps

1. Navigate to the project's root directory.
1. Run `npm install` to install the frontend dependencies.
1. Run `poetry install --with dev` to install the backend dependencies.
1. Run `poetry run ./manage.py migrate` to apply the database migrations. Development uses SQLite by default; see [below](#using-postgresql-in-development) for PostgreSQL.
1. Run `poetry run ./manage.py compilemessages` to compile the Bulgarian translation.
1. Run `poetry run ./manage.py runserver` and open http://localhost:8000.

For admin access, create a privileged user with `poetry run ./manage.py createsuperuser`. In development, emails such as the activation link are printed in the console.

## Configuration

`DJANGO_ENV` selects the settings in `contuga/settings/environments/`: `development` (the default), `production` or `test`. Anything can be overridden in `contuga/settings/environments/local.py`, which isn't committed.

These environment variables are read:

| Variable                                              | Purpose                                                                                                                              |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `DJANGO_ENV`                                          | The settings to use                                                                                                                  |
| `DATABASE_NAME`, `DATABASE_USER`, `DATABASE_PASSWORD` | The production PostgreSQL database on `localhost`; each defaults to `contuga`                                                        |
| `FIELD_ENCRYPTION_KEYS`                               | Comma-separated Fernet keys that encrypt the users' API keys. The first one encrypts and all of them decrypt, so keys can be rotated |
| `PRIVATE_MEDIA_ROOT`                                  | Where receipts are stored. Defaults to `contuga/private_media`, and must not be served publicly                                      |
| `SITE_URL`                                            | Where the site is served, for the links in reminder emails                                                                           |

Without `FIELD_ENCRYPTION_KEYS`, production can't save keys for AI providers, Trading 212 or eToro. Generate one with:

```
poetry run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Production also needs these in `local.py`: `SECRET_KEY`, `ALLOWED_HOSTS`, `RECAPTCHA_PUBLIC_KEY` and `RECAPTCHA_PRIVATE_KEY`, the Mailjet keys in `ANYMAIL`, and `GOOGLE_TRACKING_CODE` for Google Analytics (or `IS_TRACKING_ENABLED = False`).

In production the rate limits and other short-lived data are cached in the database, so that every worker sees them. `make migrate` and the Docker image create the table; otherwise run `./manage.py createcachetable` once.

`REGISTRATION_OPEN = False` closes registration on the website and in the API. The limit on registrations in the API is per IP address and expects exactly one proxy, such as the included nginx, in front of the app. With a different number, change `NUM_PROXIES` in `REST_FRAMEWORK`.

The limits for uploads and requests, the default AI models, and whether private addresses such as a local Ollama are allowed are set in [`base.py`](contuga/settings/components/base.py) and [`receipts.py`](contuga/settings/components/receipts.py).

## Scheduled jobs

Schedule these with cron in production, for example:

```
30 15 * * 1-5 cd /path/to/contuga-web && DJANGO_ENV=production poetry run ./manage.py fetch_exchange_rates
45 23 * * 1-5 cd /path/to/contuga-web && DJANGO_ENV=production poetry run ./manage.py sync_trading212
50 23 * * 1-5 cd /path/to/contuga-web && DJANGO_ENV=production poetry run ./manage.py sync_etoro
15 7 * * * cd /path/to/contuga-web && DJANGO_ENV=production SITE_URL=https://your.domain poetry run ./manage.py send_reminders
```

- `fetch_exchange_rates` saves the Bulgarian National Bank's rates, once for all users. BNB publishes them on working days, around 15:00 Sofia time. For past rates, use `--date 2026-12-08`, or `--from 2026-01-01 --to 2026-12-08`, so that net worth over time is converted with each month's own rate. Weekends are skipped, and the command pauses a second between days.
- `sync_trading212` and `sync_etoro` sync every connection, best after the US market closes. Trading 212 has no value history, so its chart of the value over time starts with the first sync. The commands wait out the brokers' rate limits, so a first sync of a long history takes a few minutes.
- `send_reminders` creates the notices, emails them to users who opted in, and deletes unfinished statement imports. It refuses to run in production without `SITE_URL`.

## Running using Docker

The project can also be started from a Docker container either by running it manually or using the existing docker-compose manifest. The latter is preconfigured to use PostgreSQL database and nginx as HTTP server. If you choose not to use docker-compose, you will have to configure these services manually.

If you want to use the debug toolbar, you should add the gateway IP of the container to `INTERNAL_IPS`. To find the IP, use `docker inspect <identifier>`.

### Using docker

Use the following steps to prepare and run the dev image:

1. Configure the database connection in the settings. You can use SQLite or configure your own database server.
1. Navigate to the project's root directory.
1. Build the image with `docker build -f Dockerfile.dev -t contuga-web .`
1. Run the docker container using `docker run -it -p 8000:8000 -v $(pwd):/usr/src/app/ contuga-web`
1. Access the app at http://localhost:8000.
1. You can now edit the source files and the changes will be applied to the running app.

Use the following steps to prepare and run the prod image:

1. Configure the database connection in the settings. You can use SQLite or configure your own database server.
1. Navigate to the project's root directory.
1. Build the image with `docker build -t contuga-web .`
1. Run the docker container using `docker run --network=host -v contuga-web-static:/usr/src/app/static -v contuga-web-media:/usr/src/app/media -v contuga-web-private:/usr/src/app/private_media -e PRIVATE_MEDIA_ROOT=/usr/src/app/private_media --env-file .env contuga-web`. `.env` holds the [environment variables](#configuration), and the private volume keeps the receipts.
1. Configure your HTTP server to connect with the running WSGI application and to serve the two directories under `/static` and `/media`. You can use the existing [nginx.conf](nginx/nginx.conf) as an example. You can check if the WSGI application is up and running by accessing http://localhost:8000.

### Using compose

If you are using the Compose plugin, Docker Compose can be used directly from the docker cli via `docker compose`. If you are using the standalone Compose, use `docker-compose`. The instruction in this section will use the Compose plugin but `docker-compose` will also work.

Use the following steps to start the app in dev mode:

1. Configure the database connection in `local.py`, with `postgres` as the host.
1. Create a `.env` file with the [environment variables](#configuration). It can be empty in dev mode.
1. Run `docker compose -f docker-compose.dev.yaml up` to start the services.
1. You can now edit the source files and the changes will be applied to the running app.
1. Access the app at http://localhost:8000.

To use `ipdb` or `pdb`, you have to attach to the container first with `docker attach contuga-web-web-1`.

Use the following steps to start the app in prod mode:

1. Configure the database connection in `local.py`, with `postgres` as the host.
1. Create a `.env` file with the [environment variables](#configuration). It can be empty in dev mode.
1. Run `docker compose up` to start the services.
1. Access the app at http://localhost.

## Development

### Tests

```
DJANGO_ENV=test poetry run ./manage.py test --parallel auto
```

The browser tests drive Firefox. Without a display, set `MOZ_HEADLESS=1`. `--parallel auto` runs one worker per CPU core, each with its own database and browser; drop it to run the tests one at a time.

On every push and pull request, [Woodpecker](https://ci.contuga.eu) runs the tests and the linters (Black, isort, Flake8 and Bandit), as set up in `.woodpecker/`. To run the checks before each commit, install the hooks with `poetry run pre-commit install`.

### Trying out the AI features

These commands use the given user's provider and API key.

```
poetry run ./manage.py try_receipt receipt.jpg --user you@example.com
poetry run ./manage.py try_questions --user you@example.com
```

`try_receipt` prints what was read from a receipt and the suggested form values. `try_questions` shows how well a provider and model understand questions about the statistics, with a set of samples about made-up categories; it sends about 40 requests.

### Using PostgreSQL in development

By default for development the project will use the `SQLite` database engine. If you prefer to use PostgreSQL, add the following in `contuga/settings/environments/local.py` or directly in `contuga/settings/environments/development.py`:

```
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'database_name',
        'USER': 'database_user',
        'PASSWORD': 'database_user_password',
        'HOST': '127.0.0.1',
        'PORT': '5432',
    }
}
```

Replace `database_name`, `database_user` and `database_user_password` with the correct database name, user and password. Change the host and port if necessary.

If you don't have a database yet, here are instructions how to set one up:

1. Make sure that your database service is up and running. If you are on Debian-based Linux distro, the easiest way to check that is by typing `service postgresql status`. If the database is not running, start it with `service postgresql start`.
1. Enter the command-line interface to PostgreSQL by typing `psql`. Based on your setup, you may need to switch to the _postgres_ user first via `sudo su - postgres`.
1. Create a new database: `CREATE DATABASE database_name;`
1. Create a new database user: `CREATE USER database_user WITH PASSWORD 'database_user_password';`
1. Grant privileges or transfer ownership:
   - To grant all privileges on the database: `GRANT ALL PRIVILEGES ON DATABASE database_name TO database_user;`
   - To transfer full ownership on the database: `ALTER DATABASE database_name OWNER TO database_user;`
