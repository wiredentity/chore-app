# Householding

A roommate chore tracker built with Flask, Jinja, MongoDB and vanilla JavaScript.
This project is an undergraduate course MVP.

## Run with Docker Compose

1. Copy `.env.example` to `.env` and replace `SECRET_KEY` with a long random
   value. For example, generate one with
   `python -c "import secrets; print(secrets.token_hex(32))"`.
2. Build and start the application and MongoDB:

   ```sh
   docker compose up --build
   ```

3. Open <http://localhost:5000>. Check application and database readiness at
   <http://localhost:5000/health>; a ready response is JSON with status `ok`.
4. Stop the services with `docker compose down`. MongoDB data remains in the
   named `mongodb_data` volume. To also remove that data, use
   `docker compose down --volumes`.

MongoDB is available to the application on the Compose network and is not
published on a host port. The local development configuration does not enable
MongoDB authentication; use synthetic data only. The Compose setup uses MongoDB
7.0 because MongoDB 8.0+ has a known startup incompatibility with Linux kernel
versions 6.19.0 through 7.0.13.

## Configuration

- `SECRET_KEY` is required and must be set in the untracked `.env` file.
- `COOKIE_SECURE=true` enables the Secure session-cookie flag when using HTTPS.
- Login sessions expire after 2 hours by default. Selecting “Remember me for 2
  weeks” makes the session persistent for 14 days.
- `MONGODB_URI` defaults to `mongodb://localhost:27017/choretracker` when
  running Flask directly. Compose sets it to the MongoDB service address.

## Current scope

Registration and login use server-rendered forms. Usernames are normalized to
lowercase, and passwords are stored as Werkzeug hashes. Registration requires
a 3–30 character username containing letters, numbers or underscores and a
password of at least 8 characters. The home page requires login; logout is a
CSRF-protected POST form. Users can create one household or join using an
8-character code. Household details and the code are shown only to members.

Household owners can create, rename, assign and delete chores on the dashboard.
Weekly chores have one assignee, who can mark them complete. Monthly chores are
shared and each household member tracks their own completion. Dashboard actions
use JSON endpoints and fetch requests with CSRF tokens. Weekly assignments
rotate through the ordered household members by elapsed weeks. Weekly and
monthly period checks use the household's local timezone and run when chores
are loaded or completion is submitted. A household-scoped activity feed records
completions and refreshes immediately after completion. The latest event scrolls
in the activity bar with local hour and minute, without seconds. The dashboard
uses a pale blue background, white rounded cards, a weekly progress bar and
member completion pills, following `references/designreference.png`. Typography
uses the system sans-serif stack; chore category icons are inline SVGs.

## Tests

Run the authentication, household and chore API tests from the project root:

```sh
python -m unittest discover -s tests -v
```

## AI tool usage

An AI coding assistant helped implement the Phase 1 application shell,
container configuration, authentication and household forms/routes, chore API,
dashboard, period scheduling, dashboard styling, tests, and setup documentation.
The project owner should review and understand the code before submission.
