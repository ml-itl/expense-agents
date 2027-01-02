# Expense agents

The expense bot rebuilt on [Hermes Agent](https://github.com/NousResearch/hermes-agent). Three agents, each with its
own Telegram bot, and one MCP server with their tools. Everything runs in Docker, as five services:

| Service | What it does | Can add |
|---|---|---|
| `mcp` | `expense-mcp/`: the tools of the agents, and the daily backup | |
| `shared` | Agent of the group | Shared expenses, paybacks |
| `reference` | Agent of the private chat of the reference person | Personal expenses |
| `other` | Agent of the private chat of the other person | Personal expenses |
| `admin` | Page to correct expenses and edit categories, from the old bot | Everything |

An agent reaches its tools at `http://mcp:8000/<its name>/mcp`. The address decides the chat, and the model cannot
change it. Before saving, the server itself asks for approval, and Hermes shows the question as a card with **Salva**
and **Annulla**. Nothing is saved until a person answers it.

The settings of Hermes are in `agents/`: `config.yaml` is the same for all, `group.md` and `private.md` are the
prompts, and `locales/` has our words for the cards.

## Setup

1. Create three **new** bots with @BotFather. Turn off the privacy mode of the one for the group (`/setprivacy`), so
   that it can read the messages there. Two programs cannot use the same bot.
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

The agents need about a minute. Then each person presses **Start** in their own bot, and the third bot goes in the
group.

After a change to `agents/` or `expense-mcp/`, run `docker compose up --build -d --force-recreate`. If a prompt changed,
also write `/new` in each chat, because an open conversation keeps the old one. To stop, run `docker compose down`.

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

- Hermes keeps the conversations in one volume per agent. `docker compose down -v` deletes those.

## Good to know

- An open card holds up its chat: later messages wait until someone taps, 10 minutes pass, or someone writes
  `/stop`. Several expenses in one message give one card after the other.
- Writing "no" or "annulla" also cancels an open card. Writing "ok" or "sì" does not save it, but `/approve` and
  a message with only 👍 do, and Hermes has no setting for that.
- Open cards are lost when an agent restarts. Nothing is saved, and the old buttons say so.
- When only `mcp` restarts, the first expense after it can fail. The agent says so, and the next one works.
- There are no Excel files and no scheduled summaries.
- Hermes changes daily, so `compose.yaml` names an exact version. Before changing it, try the new one on a copy of the
  data.
- On a Mac, set Docker Desktop to start when you sign in, and stop the computer from going to sleep.

## Tools of an agent

Two places decide what an agent can do.

**Our server** decides which of our tools each chat has. `EXPENSE_CHAT` in `compose.yaml` gives an agent its address,
and `tools.py` gives that address its tools: `_add_shared_tools` for the group, `_add_personal_tools` for both private
chats, `_add_read_tools` for all. To add a tool:

1. Write a function with `@server.tool()` in one of them. Its docstring and the descriptions of its arguments tell the
   model what it does. If it saves something, it must ask first, as the others do with a proposal and a card.
2. Add its name to the lists in `tests/test_tools.py`. If it saves something, also add it to
   `test_nothing_is_saved_without_approval`.
3. If the prompts in `agents/` say that the agent cannot do it, change them.
4. Run `docker compose up --build -d --force-recreate`, because an agent reads the list of tools only when it starts.
   `docker compose exec shared hermes mcp test expenses` shows the tools that our server offers to an agent.
5. After a change to a description or to a prompt, write `/new` in each chat: an open conversation keeps the old ones.

**Hermes** decides which servers, and which of its own tools, an agent can use. This is in `agents/config.yaml`. For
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

- Always keep `expenses` in the last list. If the list names only another server, the agent loses our tools.
- Some toolsets need a key. The agent must get it in the same way as `OPENROUTER_API_KEY`.
- The file is the same for the three agents. To change only one of them, make a copy of the file, and mount the copy for
  that agent in `compose.yaml`.
- **Never add a toolset that can run commands or write files**, such as `terminal`, `code_execution`, `file`,
  `debugging`, `coding`, `cronjob` and all those that start with `hermes-`. With them, an agent can call our server
  directly, and save without a card, also in the chat of the other person. Our cards do not cover the tools of Hermes
  or of other servers either.
- **Check the file after every change.** With an error in it, Hermes still starts, and can turn on its own tools,
  `terminal` included:

  ```bash
  docker compose up --build -d --force-recreate
  docker compose exec shared hermes config check | grep -E "✗|⚠"               # must print nothing
  docker compose exec shared hermes tools list --platform telegram | grep "✓"  # only the toolsets that you added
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
