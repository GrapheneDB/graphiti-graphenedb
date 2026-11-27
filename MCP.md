# Use the memory from Claude

Graphiti ships an MCP server, so Claude Desktop, Claude Code and other MCP clients can add to and search the same memory you built with `memory.py`.

## 1. Run Graphiti's MCP server against your GrapheneDB database

```bash
git clone https://github.com/getzep/graphiti.git
cd graphiti/mcp_server
uv sync --extra providers
```

Create `graphiti/mcp_server/.env` with your GrapheneDB connection and keys (the same values as this repo's `.env`):

```bash
NEO4J_URI=neo4j+s://YOUR-DATABASE.graphenedb.com:24786
NEO4J_USER=neo4j
NEO4J_PASSWORD=...
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
SEMAPHORE_LIMIT=5
```

**Set the embedding size to 1024.** In `config/config.yaml`, change `embedder.dimensions` from 1536 to 1024. `memory.py` uses Graphiti's default of 1024, and every tool writing to one memory must use the same size. If they differ, searches fail with *"The supplied vectors do not have the same number of dimensions"*.

```yaml
embedder:
  provider: "openai"
  model: ${EMBEDDER_MODEL:text-embedding-3-small}
  dimensions: 1024
```

Start it with Claude as the reading model. `--group-id` picks the memory: use the same name as the memory's `group` (for example `acme-logistics`, one of the sample's memories).

```bash
uv run main.py --database-provider neo4j --llm-provider anthropic \
  --model claude-haiku-5-5 --small-model claude-haiku-5-5 \
  --transport http --group-id acme-logistics
```

The server listens on `http://localhost:8000/mcp/`. It has no authentication: keep it on your own machine or behind your own network controls. Don't start it with `--host 0.0.0.0` on a public server.

## 2. Connect Claude

**Claude Code:**

```bash
claude mcp add --transport http graphiti-memory http://localhost:8000/mcp/
```

**Claude Desktop** (Settings → Developer → Edit config):

```json
{
  "mcpServers": {
    "graphiti-memory": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp/"]
    }
  }
}
```

Restart Claude Desktop. Ask it to "remember" something, or ask a question about your documents: it will use the memory's tools.

## Good to know

- The MCP server and `memory.py` share the database. Documents added with either one are searchable from both, as long as they use the same group and the same embedding size.
- `add_memory` returns at once and reads the text in the background. The new facts are searchable about 10 seconds later.
- Every "remember" from Claude is a Graphiti episode: several AI calls, about 7 seconds and $0.002 with Claude Haiku. That's fine for conversation, but use `memory.py add` for bulk imports.
