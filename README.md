# ChoreTracker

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
- `MONGODB_URI` defaults to `mongodb://localhost:27017/choretracker` when
  running Flask directly. Compose sets it to the MongoDB service address.

## Current scope

Registration and login use server-rendered forms. Usernames are normalized to
lowercase, and passwords are stored as Werkzeug hashes. Registration requires
a 3–30 character username containing letters, numbers or underscores and a
password of at least 8 characters. The home page requires login; logout is a
CSRF-protected POST form. Households, chores and dashboard actions are planned
for later milestones.

## Tests

Run the authentication tests from the project root with:

```sh
python -m unittest discover -s tests -v
```

## AI tool usage

An AI coding assistant helped implement the Phase 1 application shell,
container configuration, authentication forms and routes, tests, and setup
documentation. The project owner should review and understand the code before
submission.
