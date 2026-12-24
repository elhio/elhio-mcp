<div align="center">
  <h1>
    <img src="https://raw.githubusercontent.com/elhio/elhio-mcp/main/docs/logo.svg" width="100" alt="Elhio Logo"><br>
    Elhio MCP Server
  </h1>
  <p><em>An MCP server that lets AI agents moderate media and detect AI-generated content via the Elhio API</em></p>
  <p>
    <a href="https://pypi.org/project/elhio-mcp/"><img src="https://img.shields.io/pypi/v/elhio-mcp.svg?label=Release" alt="Release"></a>
    <a href="https://github.com/elhio/elhio-mcp/security/dependabot"><img src="https://github.com/elhio/elhio-mcp/actions/workflows/dependabot-alerts.yml/badge.svg" alt="Security"></a>
    <a href="https://opensource.org/licenses/Apache-2.0"><img src="https://img.shields.io/badge/License-Apache%202.0-blue.svg" alt="License: Apache 2.0"></a>
    <a href="https://github.com/elhio/elhio-mcp/fork"><img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome"></a>  
  </p>
</div>

## Features

**🛡️ Instant Content Moderation:** Ask your agent to check a file, and Elhio spots AI-generated, violent, or explicit 
content in your images and videos.

**📸 One Core Tool:** The agent passes to the `analyze_media` tool a local file path and receives one score per 
detection target, from 0 to 100, with Elhio's verdict and a heatmap of what it noticed. Because video analysis can take 
time, it can run as an MCP background task, so your chat never freezes while waiting for results.

**🔒 Built-in Security Controls:** You have full control over what the agent can access. The server only reads media 
from directories you explicitly allow, ignores URL fetching, and enforces strict rate limits to protect your API budget 
from runaway or looping agents.

**🧰 Extended Tools & Resources:** Beyond basic analysis, your agent can look up the spaces and detection targets of 
your account, estimate token costs before processing large files, submit feedback on results, share a result as a link, 
and read the server configuration to understand its environment.

## Prerequisites

* **Python 3.11+**
* **uv:** This project uses [uv](https://docs.astral.sh/uv/) for fast package management.
* **Elhio API Key:** You need an access token to use the Elhio API. 
  * Already have one? You're good to go.
  * Need one? Create it for free in the [Elhio dashboard](https://elhio.com/settings/account).

## Installation

You can run the server directly via `uvx` or install it using `uv`:

```bash
# run it without installing
uvx elhio-mcp

# or install it locally
uv pip install elhio-mcp
```

### Claude Code

```bash
claude mcp add elhio \
  --env ELHIO_API_KEY=your-key \
  --env ELHIO_SPACE_ID=your-space-id \
  --env ELHIO_MCP_MEDIA_ROOTS=/path/to/your/media \
  -- uvx elhio-mcp
```

### Claude Desktop, Cursor, and other JSON clients

Add the following to your MCP client configuration file (e.g., `claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "elhio": {
      "command": "uvx",
      "args": ["elhio-mcp"],
      "env": {
        "ELHIO_API_KEY": "your-key",
        "ELHIO_SPACE_ID": "your-space-id",
        "ELHIO_MCP_MEDIA_ROOTS": "/path/to/your/media"
      }
    }
  }
}
```

*Note: Set `ELHIO_MCP_MEDIA_ROOTS` to the directories the agent may read media from. Without it, the server only accepts 
files under its own working directory, which is rarely where your images are, and it refuses every path when that 
directory is the filesystem root, as it is under some desktop clients.*

### Using the On-Device Engine

For local testing, development, or small open-source projects, you can install the optional on-device engine. It 
processes media entirely on your machine, requires no API key, and makes no network calls.

```bash
uv pip install "elhio-mcp[local]"
```

Once installed, set `ELHIO_ENGINE=local` to make it the default, or pass `engine: "local"` on a single `analyze_media` 
call.

## Usage

Once connected, you can ask your AI agent to moderate or analyze files on your system.

**Try asking your AI:**
* *"Analyze ~/Pictures/holiday.jpg and tell me what Elhio found."*
* *"Check ~/Downloads/news_photo.jpg. Does this look AI-generated?"*
* *"What models and predictors are available to my account?"*

### Example Workflow: Checking an Image

**👤 User**
> Check `~/Downloads/campaign_image.png`. Is this image AI-generated?

**🤖 Agent**
> *(Calls `analyze_media`)*
> 
> Elhio checked the image. It scores 87/100 on the `AI-Generated` detection target, and Elhio's verdict is 
> "Strong Signs of AI Generation". Here is the heatmap of what Elhio noticed: *(link)*. The scores for `Violent` and 
> `Explicit` are low, with the verdicts "No Signs of Violent Content" and "No Signs of Explicit Content". Whether to 
> use the image is your call.

A score runs from 0 to 100, where higher means more strongly detected. It is not a probability. Each score comes with a 
`label`, which is Elhio's verdict on that detection target, such as "Strong Signs of AI Generation" or "No Signs of 
Violent Content". The server adds no verdict of its own and never approves or rejects media: what to do with a result is 
left to you. Results from the API also carry signed links to the heatmap (`picture_url`), to every overlay Elhio made, 
and to the stored media. These links expire.

## Available Tools & Resources

The following tools are exposed by this server, allowing your AI agent to moderate content, check account 
configurations, and work with Elhio.

* `analyze_media`: Analyze one image or video. Can run as a background task.
* `estimate_tokens`: Project the token cost of a file before spending it.
* `get_prediction`: Fetch a stored prediction and its scores, by id.
* `list_predictions`: Page through recent predictions.
* `list_spaces` / `get_space`: The spaces media can be analyzed in, with the targets they check and the media they accept.
* `list_targets`: The detection targets Elhio checks for, with their ids.
* `list_predictors`: The models available to the account.
* `submit_feedback`: Report that a result was right or wrong.
* `share_result`: Create a link to one result that a person can open.

The following resources provide the AI agent with essential context about how the server and workspaces are currently 
configured.

* `elhio://config`: View the currently resolved server configuration (API keys are redacted).
* `elhio://spaces`: Exposes the available workspaces and their configuration.

## Configuration

Every setting is an environment variable, documented in [`.env.example`](.env.example). The server reads a `.env` file 
only when `ELHIO_ENV_FILE` names it in the environment that starts the server. It ignores a `.env` it merely finds in 
its working directory, because an MCP client starts it inside whatever project you have open. The core variables are:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ELHIO_API_KEY` | — | Required for the `api` engine. |
| `ELHIO_SPACE_ID` | — | Default space to analyze in. |
| `ELHIO_ENGINE` | `api` | `api` or `local`. |
| `ELHIO_ENV_FILE` | — | Env file to read, such as `.env`. Without it no file is read. |
| `ELHIO_MCP_MEDIA_ROOTS` | working directory | Directories media may be read from, separated like `PATH`. |
| `ELHIO_MCP_MAX_MEDIA_BYTES` | `104857600` | Largest accepted file. |
| `ELHIO_MCP_DEFAULT_POLL_TIMEOUT` | `90` | Seconds `analyze_media` waits for Elhio to finish processing. |
| `ELHIO_MCP_PREDICTION_REQUESTS_PER_MINUTE` | `30` | Budget for the billable tools. |
| `ELHIO_MCP_ENABLE_TASKS` | `true` | Run `analyze_media` as a background task. |
| `ELHIO_MCP_DOCKET_URL` | `memory://` | Task backend. Use Redis for multi-worker HTTP. |
| `ELHIO_MCP_AUTH_TOKEN` | — | Bearer token every request to the HTTP transport must carry. |

`ELHIO_MCP_DEFAULT_POLL_TIMEOUT` bounds the processing wait only: each request to the API has its own `ELHIO_TIMEOUT` 
and `ELHIO_MAX_RETRIES`, so a call can run for several minutes when the network stops answering.

### Running over HTTP

```bash
ELHIO_MCP_AUTH_TOKEN=a-long-random-value elhio-mcp --transport http --port 9000
```

Over HTTP every caller acts with your API key: it can spend tokens and read any media under the configured directories. 
The server binds to `127.0.0.1` unless you pass `--host`. Before binding to another address, set `ELHIO_MCP_AUTH_TOKEN` 
so that every request must carry it as a bearer token, and put TLS in front of the server at a proxy, because the token 
and the media otherwise travel in clear.

The default `memory://` task backend keeps task state inside one process. Behind more than one worker, point 
`ELHIO_MCP_DOCKET_URL` at Redis, or a task started on one worker will be invisible to the next request. 
`ELHIO_MCP_DOCKET_NAME` and `ELHIO_MCP_DOCKET_CONCURRENCY` set the queue name and the per-worker concurrency. Treat 
that Redis as part of the server and use a private instance with authentication over `rediss://`: whoever can write to 
it can run code in every server reading the queue, and task arguments and results are stored there in clear.

*Note: FastMCP reads the same three as `FASTMCP_DOCKET_URL`, `FASTMCP_DOCKET_NAME`, etc. Both spellings work and
the `ELHIO_MCP_` one wins.*

## Development

This project uses [uv](https://docs.astral.sh/uv/) for package and environment management. A single `uv sync` creates the `.venv`, reads 
`uv.lock`, and installs everything exactly as it was locked. The test suite is fully mocked, so there is no API key to 
obtain and no network access at any point.

```bash
# set up the environment
uv sync

# try it by hand
uv run fastmcp dev inspector elhio_mcp -m

# build for production
uv build
```

The [Contributing Guide](https://github.com/elhio/elhio-mcp/blob/main/CONTRIBUTING.md) covers the rest: linting 
and type checking, the documentation build, working against the optional local engine, and testing end-to-end against 
a live API.

## Contributing

We welcome contributions! Please note that all contributors must sign our automated CLA. Read more in our 
[Contributing Guide](https://github.com/elhio/elhio-mcp/blob/main/CONTRIBUTING.md).

## License

This repository and its corresponding PyPI package are licensed under the Apache v2.0 (Apache-2.0) - see the 
[LICENSE](https://github.com/elhio/elhio-mcp/blob/main/LICENSE) file for details. 
