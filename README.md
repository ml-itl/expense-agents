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

After a change to an env file, `agents/` or `expense-mcp/`, run `docker compose up --build -d --force-recreate`: without
the last option, the agent can keep the old settings or the old list of tools. If a prompt changed, also write `/new` in
each chat, because an open conversation keeps the old one. To stop, run `docker compose down`.

## Admin page

<http://127.0.0.1:8001/admin>, only on the machine that runs the agents. From another device:

```bash
ssh -L 8001:127.0.0.1:8001 <user>@<mac-mini>
```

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

- Hermes keeps the conversations in the volume of the agent, with a copy of the OpenRouter key.
  `docker compose down -v` deletes it.

## Good to know

- An open card holds up its chat: later messages wait until someone taps, 10 minutes pass, or someone writes
  `/stop`. Several expenses in one message give one card after the other.
- Writing "no" or "annulla" also cancels an open card. Writing "ok" or "sì" does not save it, but `/approve` and
  a message with only 👍 do, and Hermes has no setting for that.
- When the agent restarts, the three chats stop together, and open cards are lost. Nothing is saved, and the old
  buttons say so.
- A chat without a route in `agents/gateway.yaml` has no tools and no model, so it cannot save anything.
- When only `mcp` restarts, the first expense after it can fail. The agent says so, and the next one works.
- There are no Excel files and no scheduled summaries.
- Hermes changes daily, so `compose.yaml` names an exact version. Before changing it, try the new one on a copy of the
  data.
- On a Mac, set Docker Desktop to start when you sign in, and stop the computer from going to sleep.

## Tools of a chat

Two places decide what the agent can do in a chat.

**Our server** decides which of our tools each chat has. `EXPENSE_CHAT`, in the `.env` of each profile, gives the chat
its address, and `tools.py` gives that address its tools: `_add_shared_tools` for the group, `_add_personal_tools` for
both private chats, `_add_read_tools` for all. To add a tool:

1. Write a function with `@server.tool()` in one of them. Its docstring and the descriptions of its arguments tell the
   model what it does. If it saves something, it must ask first, as the others do with a proposal and a card.
2. Add its name to the lists in `tests/test_tools.py`. If it saves something, also add it to
   `test_nothing_is_saved_without_approval`.
3. If the prompts in `agents/` say that the agent cannot do it, change them.
4. Run `docker compose up --build -d --force-recreate`, because the agent reads the list of tools only when it starts.
   `docker compose exec agent hermes -p shared mcp test expenses` shows the tools that our server offers to the group.
   For the private chats, write `-p reference` or `-p other`.
5. After a change to a description or to a prompt, write `/new` in each chat: an open conversation keeps the old ones.

**Hermes** decides which servers, and which of its own tools, a chat can use. This is in `agents/config.yaml`. For
example, these lines take away `query_expenses`, and add another server and the toolset `web` of Hermes. Change the
lines that are already in the file and add only the new ones, because a repeated name is a formatting error:

```yaml
mcp_servers:
  expenses:  # keep its other lines
    tools: {resources: false, prompts: false, exclude: [query_expenses]}
  maps:
    url: "http://maps:8000/mcp"
    tools: {resources: false, prompts: false}
platform_toolsets:
  telegram: [expenses, maps, web]
```

- Always keep `expenses` in the last list. If the list names only another server, the chats lose our tools.
- Some toolsets need a key. Each profile must get it in the same way as `OPENROUTER_API_KEY`.
- The file is the same for the three chats. To change only one of them, make a copy of the file, and mount the copy for
  that profile in `compose.yaml`.
- Keep `telegram: []` in `agents/gateway.yaml`: it is for the chats without a route.
- **Never add a toolset that can run commands or write files**, such as `terminal`, `code_execution`, `file`,
  `debugging`, `coding`, `cronjob` and all those that start with `hermes-`. With them, the agent can call our server
  directly, and save without a card, also in the chat of the other person. It can also read the conversations and the
  keys of all the chats. Our cards do not cover the tools of Hermes or of other servers either.
- **Check both files after every change.** With an error in one of them, Hermes still starts, and can turn on its own
  tools, `terminal` included:

  ```bash
  docker compose up --build -d --force-recreate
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
| `db.py` | What is read and saved, and how amounts are rounded and split |
| `backups.py` | The daily copy of the database |
| `config.py` | Settings and roles |

`tests/schema.sql` is a copy of the tables of the old bot, which creates them. Run the checks from `expense-mcp/`:

```bash
cd expense-mcp
uv run ruff check && uv run ruff format && uv run ty check && uv run pytest
```
