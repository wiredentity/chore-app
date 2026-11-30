# Householding

**Project summary:** Householding is a roommate chore tracker for organizing shared monthly chores and individually assigned weekly chores.

**GitHub repository:** `[Add your GitHub repository URL here]`

**Canvas video:** `[Add your Canvas video link here]`

## Tech stack

- Docker Engine and Docker Compose
- Python 3.12
- Flask 3.1.0
- Flask-WTF 1.2.1 and WTForms
- MongoDB Docker image `mongo:7.0` with PyMongo 4.10.1
- Jinja templates, HTML, and CSS
- Client-side JavaScript: vanilla JavaScript only; no JavaScript libraries
- `tzdata` 2025.2 for IANA timezone rules in minimal containers

MongoDB 7.0 is used because MongoDB 8.0+ failed to start on the project's Linux kernel version. MongoDB is available only on the Compose network and is not published on a host port.

## Run locally

Prerequisites: Docker Engine and the Docker Compose plugin.

1. From the repository root, copy the example environment file:

   ```sh
   cp .env.example .env
   ```

2. Replace the placeholder `SECRET_KEY` value in `.env` with a long random value. Generate one with:

   ```sh
   python3 -c 'import secrets; print(secrets.token_hex(32))'
   ```

3. Build and start Flask and MongoDB:

   ```sh
   docker compose up --build
   ```

4. Visit <http://localhost:5000>. Flask is published on host port **5000**. Check Flask and MongoDB readiness at <http://localhost:5000/health>; both status fields should be `ok`.

5. Stop the app with `Ctrl+C`, or in another terminal run:

   ```sh
   docker compose down
   ```

MongoDB data is stored in the named `mongodb_data` volume and remains after `docker compose down`. To remove the database volume too, run:

```sh
docker compose down --volumes
```

The local Compose database does not enable MongoDB authentication. Use synthetic classroom data, not real roommate credentials.

## Configuration and behavior

- `SECRET_KEY` is required in the untracked `.env` file.
- Set `COOKIE_SECURE=true` when serving over HTTPS to enable the Secure session-cookie flag.
- Login sessions expire after 2 hours by default. Selecting **Remember me for 2 weeks** creates a persistent 14-day session.
- Account deletion requires the current password. A regular member is removed
  from their household, their activity is deleted, and their weekly chores are
  reassigned to the owner. Owners must delete the household first.
- When a household member leaves or is removed, their weekly assignments transfer to the owner and their monthly completion entries are removed. The owner can delete the household; its users are detached and its chores and activity records are deleted.
- Weekly chores rotate by elapsed weeks, and monthly completion resets at the household's local month boundary. These checks happen when chores load or completion is submitted.

## Run tests

The tests use fake MongoDB collections and synthetic dates; a running MongoDB instance is not required. From the repository root:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## AI tool usage

An AI coding assistant helped implement the Flask application, authentication and household workflows, chore API and dashboard, scheduling, tests, and documentation. The project owner should review and understand the code before submission.
