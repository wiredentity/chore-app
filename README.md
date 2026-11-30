# Householding

**Project summary:** Householding is a roommate chore tracker for organizing shared monthly chores and individually assigned weekly chores.

**GitHub repository:** https://github.com/wiredentity/chore-app

**Canvas video:** https://canvas.uoregon.edu/files/folder/users_141653/Uploaded%20Media?preview=26006372

**Alternative Video Link:** https://drive.google.com/file/d/1P1L2i3u_d_urcovmV1RYQhh8KBvOyD2b/view?usp=sharing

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


## Project Assignment Q&A

#### What is cool about your project?

My project uses a simple workflow and a clean user interface to help track weekly and monthly chores for a household. Automatic chore rotation was an integral part of my design for weekly chores. 

Though others might find it boring, my project allowed me an opportunity to develop a tool that directly assists the people around me in our daily life. Since this is an MVP, it is not currently extremely feature-rich, but even if I continued development, I actually prefer the ease of use and clarity of design. I often find that productivity software and these kinds of apps are needlessly bloated. Having a breadth of tools and customization options sounds like it would be great, but I find more and more that I want my tools to be minimal, focused, and streamlined so that they actually feel useful and do not enable sensory overload. KISS principles are enduring for a reason.

#### What AI tool(s) did you use, and for what specific tasks 

Primarily, I used OpenCode connected to GPT 6 Luna as a coding agent containerized using Podman. Opencode handled the majority of development with careful oversight. I also used the browser version of ChatGPT to assist me in configuring the agent and translating my design draft into a multi-phase development plan to be implemented by my agent. 

#### What did you learn by applying the code / building the project?

The project gave me a much better understanding of how to effectively use AI in a software development context. 

Something I learned that I found very interesting is how much the time you spend prepping your plan beforehand correlates to success in an agent-driven development workflow. I spent a lot of time outlining the exact details of my design plan, how I wanted the agent to behave, phases of development for testing features as we went, and various markdown files for tracking plans and implementations. The time I spent being extremely precise made it so that when I went to actually start developing, it was extremely frictionless, and I rarely had to cut any code or correct features regurgitated by the model.  
  
When using LLMs for help in CS previously, it often felt like I needed to endlessly correct the model and micromange every step. Even then I would still get garbage output. Working with agents for this project showed me how much the context you give these systems can result in success. This isn't an extremely novel revelation or anything, but it was my first chance to get hands-on experience working with local agents. Even when "vibe coding," there is still a lot of engineering that goes into creation that I used to write off. I designed how I wanted all the systems to work, how the API routing is structured, how I want the UI to be laid out, what the Tech stack is, how the components talk to each other, etc. The model assisted me in translating these ideas into code. Even then, I still needed to understand how the code worked before moving on.

#### What were the main technical challenges? How did you solve them?

I have worked with LLMs a substantial amount, but I have never gone through the process of configuring my own agents. For safety reasons, I configured a machine I had lying around to be a fresh development environment and had to familiarize myself on how to safely run and sandbox agents. Especially since we are working with docker, I had to be extremely careful with how I outlined parameters and rules for the agent as to not accidentally give it root access or any number of other nightmare scenarios.
