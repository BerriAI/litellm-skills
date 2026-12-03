# litellm skills

<!-- yarkr:badges:start -->
[![Indexed on Yarkr](https://api.yarkr.com/functions/v1/api/api/v1/badges/repos/BerriAI/litellm-skills/version.svg)](https://yarkr.com/arks/berriai/litellm-skills)
<!-- yarkr:badges:end -->

[Agent Skills](https://agentskills.io) for managing live LiteLLM proxy deployments. Requires `curl`.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/BerriAI/litellm-skills/main/install.sh | sh
```

<!-- yarkr:install:start -->
## Install with Yarkr

This repo is indexed on [Yarkr](https://yarkr.com/arks/berriai/litellm-skills) as the ark [berriai/litellm-skills](https://yarkr.com/arks/berriai/litellm-skills), so its skills install into Claude Code, Codex, Cursor and other agent harnesses with one command.

### CLI

Install the whole ark, which Yarkr keeps equal to this repo:

```bash
npx yarkr-cli sync berriai/litellm-skills
```

Or add individual skills:

```bash
npx yarkr-cli add skill:berriai/litellm-skills/add-agent
npx yarkr-cli add skill:berriai/litellm-skills/add-key
npx yarkr-cli add skill:berriai/litellm-skills/add-mcp
```

No Node.js? `curl -fsSL https://yarkr.com/install.sh | sh` (macOS, Linux) or `irm https://yarkr.com/install.ps1 | iex` (Windows PowerShell) installs `yarkr` as a standalone binary; then type `yarkr` in place of `npx yarkr-cli`.

### MCP

Connect your agent to the ark over MCP:

```bash
npx yarkr-cli mcp add berriai/litellm-skills
```

Or point any MCP client at `https://api.yarkr.com/functions/v1/api/mcp/o/berriai/litellm-skills`.
<!-- yarkr:install:end -->

## Skills

### Users
| Skill | Description |
|-------|-------------|
| [`add-user`](add-user/) | Create a user with email, role, budget, and model access. |
| [`update-user`](update-user/) | Update budget, role, or model access for an existing user. |
| [`delete-user`](delete-user/) | Delete one or more users. |

### Teams
| Skill | Description |
|-------|-------------|
| [`add-team`](add-team/) | Create a team with budget and model limits. |
| [`update-team`](update-team/) | Update budget, models, or rate limits for an existing team. |
| [`delete-team`](delete-team/) | Delete one or more teams. |

### API Keys
| Skill | Description |
|-------|-------------|
| [`add-key`](add-key/) | Generate an API key scoped to a user, team, budget, and expiry. |
| [`update-key`](update-key/) | Update budget, models, or expiry for an existing key. |
| [`delete-key`](delete-key/) | Delete one or more API keys by value or alias. |

### Organizations
| Skill | Description |
|-------|-------------|
| [`add-org`](add-org/) | Create an organization with budget and model access. |
| [`delete-org`](delete-org/) | Delete one or more organizations. |

### Models
| Skill | Description |
|-------|-------------|
| [`add-model`](add-model/) | Add any LLM provider (OpenAI, Azure, Anthropic, Bedrock, Ollama…) and test it. |
| [`update-model`](update-model/) | Rotate credentials or change the underlying deployment for a model. |
| [`delete-model`](delete-model/) | Remove a model from the proxy. |

### MCP Servers
| Skill | Description |
|-------|-------------|
| [`add-mcp`](add-mcp/) | Register an MCP server (SSE, HTTP, or stdio). |
| [`update-mcp`](update-mcp/) | Update URL, credentials, or allowed tools for an MCP server. |
| [`delete-mcp`](delete-mcp/) | Remove an MCP server registration. |

### Agents
| Skill | Description |
|-------|-------------|
| [`add-agent`](add-agent/) | Create an AI agent backed by a model and optional MCP servers. |
| [`update-agent`](update-agent/) | Swap the model or update description and limits for an agent. |
| [`delete-agent`](delete-agent/) | Remove an agent. |

### Usage
| Skill | Description |
|-------|-------------|
| [`view-usage`](view-usage/) | Query daily spend and token activity by user, team, org, or model. |

### Upgrades
| Skill | Description |
|-------|-------------|
| [`upgrade-risk`](upgrade-risk/) | Check what a version upgrade or config change breaks for this deployment, from its config, traffic, the release notes and the migrations. Read-only. Also needs `git` and `python3`. |

## Requirements

- `curl` installed
- A running LiteLLM proxy
- A proxy admin key (not a virtual key scoped to `llm_api_routes`)

## License

MIT
