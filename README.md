# Expense agents

The expense bot rebuilt on [Hermes Agent](https://github.com/NousResearch/hermes-agent). One Telegram bot serves three
chats, and one MCP server has the tools. Everything runs in Docker, as three services:

| Service | What it does |
|---|---|
| `mcp` | `expense-mcp/`: the tools, and the daily backup |
| `agent` | Hermes, which answers in the three chats |
| `admin` | Page to correct expenses and edit categories, from the old bot |

Each chat has its own
[profile](https://hermes-agent.nousresearch.com/docs/user-guide/multi-profile-gateways#routing-shared-bot-chats-to-profiles-profile_routes)
of Hermes, with its own prompt, tools and conversation:

| Profile | Chat | Can add |
|---|---|---|
| `shared` | The group | Shared expenses, paybacks |
| `reference` | Private chat of the reference person | Personal expenses |
| `other` | Private chat of the other person | Personal expenses |

Telegram sends the ID of the chat with every message, and Hermes uses it to choose the profile. A profile reaches its
tools at `http://mcp:8000/<its name>/mcp`. The model cannot change either of them. Before saving, the server itself
asks for approval, and Hermes shows the question as a card with **Salva** and **Annulla**. Nothing is saved until a
person answers it.

The settings of Hermes are in `agents/`: `gateway.yaml` has the bot and the chat of each profile, `config.yaml` is the
same for the three profiles, `group.md` and `private.md` are the prompts, and `locales/` has our words for the cards.

## Setup

1. Create a **new** bot with @BotFather, because two programs cannot use the same one. Turn off its privacy mode
   (`/setprivacy`), so that it can read the messages of the group.
2. Fill in the settings. `.env` is the only file to fill in:

   ```bash
   cp .env.example .env && chmod 600 .env
   ```

3. Make a copy of the database of the old bot, with the command in its README under "Data". Save it in the folder of
   `BACKUP_PATH` as `expenses.db`.
4. Create the volume of the database and put the copy in it:

   ```bash
   docker compose build
   docker volume create expense-agents_expenses
   docker compose run --rm mcp cp /backups/expenses.db /data/
   ```

5. Start everything, and read what it does:

   ```bash
   docker compose up -d
   docker compose logs -f
   ```

The agent needs about a minute. Then add the bot to the group, and each person presses **Start** in their private chat
with it.

After a change to `.env`, `agents/` or `expense-mcp/`, run `docker compose up --build -d --force-recreate`: without
the last option, the agent can keep the old settings or the old list of tools. If a prompt changed, also write `/new` in
each chat, because an open conversation keeps the old one. To stop, run `docker compose down`.

## Admin page

<http://127.0.0.1:8001/admin>, only on the machine that runs the agents. From another device:

```bash
ssh -L 8001:127.0.0.1:8001 <user>@<mac-mini>
```

## Traces

The agent can send traces to [Langfuse](https://langfuse.com), a tool like LangSmith. Each message becomes a trace, with
the calls to the model, the tools it called, the tokens, the time and an estimate of the cost.

To turn it on, make a project in Langfuse, put its keys in `.env`, and run `docker compose up -d --force-recreate`. Each
chat is an environment there: `shared`, `reference` or `other`. Without keys nothing is sent, and the log says so. If
traces do not arrive, look for `Failed to export` or `NOT be emitted` in `docker compose logs agent`.

Traces leave this computer, without the texts of the conversations. To see what the model read and wrote, set
`HERMES_LANGFUSE_CAPTURE=sanitized` in `.env`: then the messages go too, with names and amounts, also those of the
private chats. A mistyped value does the same. Of what the model read, there are only the last 12 messages, so in a long
chat the prompt is missing.

To keep everything at home, run Langfuse yourself and set `HERMES_LANGFUSE_BASE_URL`. If it runs on the same Mac, the
address starts with `http://host.docker.internal`, because `localhost` is the container of the agent.

## Data

- The database is in the Docker volume `expense-agents_expenses`, not in a folder: on a Mac, a folder shared with Docker
  can corrupt it. `docker compose down -v` does not delete the volume, but `docker volume rm` does.
- Every day the server saves a copy in `BACKUP_PATH`, such as `expenses-2027-01-02.db`. It is one plain file, safe to
  open and to copy. Old copies are never deleted. If a backup fails, only `docker compose logs mcp` says so.
- To go back to a copy, which replaces everything saved after it:

  ```bash
  docker compose down
  docker compose run --rm mcp sh -c "rm -f /data/expenses.db* && cp /backups/expenses-2027-01-02.db /data/expenses.db"
  docker compose up -d
  ```

- Hermes keeps the conversations in the volume of the agent, with a copy of the keys of OpenRouter and Langfuse.
  `docker compose down -v` deletes it.

### SQLite or Postgres

SQLite is enough here: two people, one computer, and a backup that is one file. Postgres, for example on Supabase, is
worth it when the database must be on another machine, or when other apps must read it. In exchange, there is one more
service to run or to rent.

`db.py` uses SQLAlchemy, so its queries also work on Postgres 17, once the tables are changed as below: we tried them.
Django has an admin page of its own, but the old bot already has one, made with SQLAlchemy. A move to Postgres has to:

- copy the data, add a driver, and let the server open a database that is not a file: `config.py`, `db.py`,
  `compose.yaml` and the tests;
- change how the database computes the two shares, in `models.py`. Postgres 17 must store them, and cannot compute one
  from the other. It also needs `BIGINT`: with `INTEGER`, an expense above about 2,147 euros can fail;
- let the model write SQL for Postgres, with a read-only user and a time limit: `queries.py` and `tools.py`;
- replace `backups.py`, which copies a SQLite file;
- change the admin page, which opens the same file.

## Good to know

- An open card holds up its chat: later messages wait until someone taps, 2 minutes pass, or someone writes
  `/stop`. Several expenses in one message give one card after the other.
- Writing "no" or "annulla" also cancels an open card. Writing "ok" or "sì" does not save it, but `/approve` and
  a message with only 👍 do, and Hermes has no setting for that.
- When the agent restarts, the three chats stop together, and open cards are lost. Nothing is saved, and the old
  buttons say so.
- A chat without a route in `agents/gateway.yaml` has no tools and no model, so it cannot save anything.
- When only `mcp` restarts, the first expense after it can fail. The agent says so, and the next one works.
- There are no Excel files and no scheduled summaries.
- Hermes changes daily, so `agents/Dockerfile` names an exact version. Before changing it, try the new one on a copy of
  the data.
- On a Mac, set Docker Desktop to start when you sign in, and stop the computer from going to sleep.

## Tools of a chat

Two places decide what the agent can do in a chat:

- **Our server** decides which of our tools each chat has, in `expense-mcp/expense_mcp/tools.py`: `_add_shared_tools`
  for the group, `_add_personal_tools` for both private chats, `_add_read_tools` for all.
- **Hermes** decides which servers, and which of its own tools, the chats can use, in `agents/config.yaml`:
  `mcp_servers` and `platform_toolsets`. Today they have only our server.

**Never add a toolset that can run commands or write files**, such as `terminal`, `code_execution` or `file`. With them,
the agent can call our server directly, and save without a card, also in the chat of the other person. It can also read
the conversations of all the chats, and the keys.

**Check both files of settings after every change.** With a repeated or misspelled name in one of them, Hermes still
starts, and can turn on its own tools, `terminal` included:

```bash
# agents/config.yaml: the first must print nothing, the second only the toolsets that you added
docker compose exec agent hermes -p shared config check | grep -E "✗|⚠"
docker compose exec agent hermes -p shared tools list --platform telegram | grep "✓"
# agents/gateway.yaml: must print nothing
docker compose exec agent hermes tools list --platform telegram | grep "✓"
```

## Development

The server is a Python project of its own, in `expense-mcp/`. In `expense-mcp/expense_mcp/`:

| Module | What it holds |
|---|---|
| `main.py` | Reads the settings and starts the server |
| `app.py` | One address per chat, and the task that makes the backups |
| `tools.py` | The tools of each chat, and the approval before a write |
| `cards.py` | The text of the cards |
| `queries.py` | The SQL written by the model, read-only |
| `models.py` | The tables, as models of SQLAlchemy |
| `db.py` | What is read and saved, and how amounts are rounded and split |
| `backups.py` | The daily copy of the database |
| `config.py` | Settings and roles |

`tests/schema.sql` is a copy of the tables of the old bot, which creates them. A test compares the models with it. Run
the checks from `expense-mcp/`:

```bash
cd expense-mcp
uv run ruff check && uv run ruff format && uv run ty check && uv run pytest
```
