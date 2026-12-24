# contuga-web

Simple web-based expense manager application.

## Setup

### Prerequisites

The following requirements need to be satisfied to setup the project.

1. [**Python**](https://www.python.org/) - While the project may work with any Python version above 3.5 it is actively developed using 3.10 and it is the officially supported version. Use any other Python version at your own risk.
1. [**Poetry**](https://python-poetry.org/) - Used for installing and managing backend dependencies.
1. [**NodeJS**](https://nodejs.org/) - The project is currently using the latest LTS version.
1. [**NPM**](https://www.npmjs.com/) - Used for installing frontend dependencies. Use the one that usually comes with the latest LTS version of Node but a newer one should also work.
1. [**SassC**](https://github.com/sass/sassc) - The project uses SassC libsass driver for compiling Sass code to plain CSS. Check the official repository to find out how to get SassC installed on your system. For Debian-based Linux distributions, you can just install it - `sudo apt install sassc`.

### Installation steps

1. Navigate to the project's root directory.
1. Run `npm install` to install the frontend dependencies.
1. Execute `poetry install --with dev` to install the backend dependencies.
1. Type `poetry run ./manage.py migrate` to apply all database migrations. Currently, the default database is SQLite. Edit the settings.py file if you want to use MySQL/MariaDB or PostgreSQL. Read the official Django [documentation](https://docs.djangoproject.com/en/4.2/ref/databases/) to learn more.

### Development

Start the development server using `poetry run python manage.py runserver` and navigate to http://localhost:8000 in your browser.
If you need admin access you can create a privileged user by executing `poetry run python manage.py createsuperuser`.
If you need to execute something else within the project's environment, prefix the command with `poetry run`.

### Reminders

The app keeps notices when a budget is nearly spent or over, and before a recurring payment is due. Users see them under the bell in the navigation, and can opt into emails in their settings. To create the notices and send the emails daily, schedule:

```
15 7 * * * cd /path/to/contuga-web && SITE_URL=https://your.domain poetry run ./manage.py send_reminders
```

`SITE_URL` is where the site is served, for the links in the emails; the command refuses to run in production without it.

### Rate limits

In production the rate limits and other short-lived data are cached in the database, so that every worker sees them. `make migrate` and the Docker image create the table; otherwise run `./manage.py createcachetable` once.

### Investments

Users connect Trading 212 with a read-only API key, in Settings. The sync reads the account's history, trades and holdings, and keeps the portfolio's value for each day. Trading 212 has no value history, so the chart of the value over time starts with the first sync. To sync every connection daily, after the US market closes:

```
45 23 * * 1-5 cd /path/to/contuga-web && poetry run ./manage.py sync_trading212
```

The command waits out Trading 212's rate limits, so a first sync of a long history takes a few minutes.

eToro is connected the same way, with a public API key and a user key that only read. Each position opened is a buy and each close a sale, in USD, booked in the dollar account the user picks; dividends are booked when their position closes, since eToro reports them per position. eToro's API has no deposits or withdrawals, so those are recorded as transfers. The first sync also fills the last year of daily values. To sync daily:

```
50 23 * * 1-5 cd /path/to/contuga-web && poetry run ./manage.py sync_etoro
```

Portfolios without an API, such as bonds, are kept by hand: trades, payments and current prices are entered on the portfolio's page. Trades of either kind, and payments entered by hand, are booked as transactions in the portfolio's account in their currency. The analytics page (also under `/api/investment-analytics/`) reports in the base currency, and its sales and payments reports export to CSV with each day's rate, for a tax return. With an AI provider set up for receipts, the instrument page can suggest a sector, and the allocation tab links to a page that suggests all the missing ones.

### Questions about the statistics

With an AI provider set up and "AI in statistics" turned on in Settings, the Ask tab in Statistics answers questions with charts and tables. The provider gets the question and the names of the user's categories, tags and accounts, and answers with a description of an analysis; Contuga checks it and calculates the figures itself. The provider then gets the totals to put them into words, and a text with numbers that aren't among them is left out. Single transactions and their descriptions are never sent.

To see how well a provider and model understand questions, run a set of samples about made-up categories. It uses that user's API key and sends about 40 requests:

```
poetry run ./manage.py try_questions --user you@example.com
```

### Tests

```
DJANGO_ENV=test poetry run ./manage.py test --parallel auto
```

The browser tests drive Firefox. Without a display, set `MOZ_HEADLESS=1`. `--parallel auto` runs one worker per CPU core, each with its own database and browser; drop it to run the tests one at a time.

On every push and pull request, [Woodpecker](https://ci.contuga.eu) runs the tests and the linters, as set up in `.woodpecker/`.

### Exchange rates

Statistics convert totals into each user's base currency with their exchange rates. Rates can be entered by hand, fetched from the Exchange rates page, or fetched for every user with a base currency from the Bulgarian National Bank:

```
poetry run ./manage.py fetch_exchange_rates            # today
poetry run ./manage.py fetch_exchange_rates --date 2026-12-08
poetry run ./manage.py fetch_exchange_rates --from 2026-01-01 --to 2026-12-08
```

`--from` and `--to` fill in past rates, for example so that net worth over time is converted with each month's own rate. Weekends are skipped, and the command pauses a second between days.

BNB publishes rates on working days, around 15:00 Sofia time. To fetch them daily, schedule the command with cron, for example:

```
30 15 * * 1-5 cd /path/to/contuga-web && poetry run ./manage.py fetch_exchange_rates
```

### Running using Docker

The project can also be started from a Docker container either by running it manually or using the existing docker-compose manifest. The latter is preconfigured to use PostgreSQL database and nGINX as HTTP server. If you choose not to use docker-compose, you will have to configure these services manually.

If you want to use the debug toolbar, you should add the gateway IP of the container to `INTERNAL_IPS`. To find the IP, use `docker inspect <identifier>`.

#### Using docker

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
1. Run the docker container using `docker run --network=host -v contuga-web-static:/usr/src/app/static -v contuga-web-media:/usr/src/app/media contuga-web`
1. Configure your HTTP server to connect with the running WSGI application and to serve the two directories under `/static` and `/media`. You can use the existing [nginx.conf](nginx/nginx/conf) as an example. You can check if the WSGI application is up and running by accessing http://localhost:8000.

#### Using compose

If you are using the Compose plugin, Docker Compose can be used directly from the docker cli via `docker compose`. If you are using the standalone Compose, use `docker-compose`. The instruction in this section will use the Compose plugin but `docker-compose` will also work.

Use the following steps to start the app in dev mode:

1. Configure the database connection in the settings.
1. Run `docker compose -f docker-compose.dev.yaml up` to start the services.
1. You can now edit the source files and the changes will be applied to the running app.
1. Access the app at http://localhost:8000.

To use `ipdb` or `pdb`, you have to attach to the container first with `docker attach contuga-web-web-1`.

Use the following steps to start the app in prod mode:

1. Configure the database connection in the settings.
1. Run `docker compose up` to start the services.
1. Access the app at http://localhost.

### Using PostgreSQL database in development:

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
1. Create a new database user: `CREATE USER database_user WITH PASSWORD database_user_password;`
1. Grant privileges or transfer ownership:
   - To grant all privileges on the database: `GRANT ALL PRIVILEGES ON DATABASE database_name TO database_user;`
   - To transfer full ownership on the database: `ALTER DATABASE database_name OWNER TO database_user;`
