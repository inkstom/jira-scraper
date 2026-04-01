# Jira Standup Export Tool

Scrapes Jira issues (assigned, board, full backlog, sprints) and exports them as both **formatted markdown reports** and **raw JSON** for analysis.

## Setup

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**

   Copy the example file and fill in your credentials:
   ```bash
   cp .env.example .env
   ```

   Or set them directly:
   ```bash
   export ATLASSIAN_API_TOKEN="your-api-token-here"
   export ATLASSIAN_EMAIL="your-email@example.com"
   ```

   Generate an API token at: https://id.atlassian.com/manage-profile/security/api-tokens

## Usage

```bash
# Basic run (uses .env or environment variables)
python jira_standup_export.py

# Custom board and output directory
python jira_standup_export.py --board-id 1234 --output-dir ./my-output

# Skip backlog (faster if you only need current sprint work)
python jira_standup_export.py --no-backlog

# Skip raw JSON output (only generate markdown report)
python jira_standup_export.py --no-raw

# Verbose logging for debugging
python jira_standup_export.py -v
```

### CLI Options

| Flag | Description | Default |
|------|-------------|---------|
| `--base-url` | Jira instance URL | `JIRA_BASE_URL` env var or `https://hebecom.atlassian.net` |
| `--board-id` | Board ID to scrape | `JIRA_BOARD_ID` env var or `4863` |
| `--output-dir` | Output base directory | `OUTPUT_DIR` env var or `./output` |
| `--no-backlog` | Skip backlog fetch | `false` |
| `--no-raw` | Skip raw JSON output | `false` |
| `-v, --verbose` | Enable debug logging | `false` |

### Configuration Precedence

CLI flags > Environment variables > `.env` file > Built-in defaults

## Output Structure

```
output/
├── raw/
│   └── 2025-01-15/
│       ├── my_issues.json        # Raw API responses for assigned issues
│       ├── board_issues.json     # Raw API responses for board issues
│       ├── backlog_issues.json   # Raw API responses for full backlog
│       └── sprints.json          # Raw API responses for sprint data
└── reports/
    └── jira-standup-2025-01-15.md  # Formatted markdown report
```

### Markdown Report Sections

- **Sprints** — Active and upcoming sprints with dates
- **My Assigned Issues** — Issues assigned to you (last 2 weeks), grouped open/closed by date
- **Board Issues** — All board issues (last 2 weeks), grouped open/closed by date
- **Backlog Issues** — Full backlog (no time filter), grouped open/closed by date

### Issue Fields

Each issue includes: key, summary, type, priority, status, assignee, reporter, sprint, story points, parent/epic, due date, labels, components, fix versions, comments count, created/updated dates, and description.

## Data Scraped

| Source | API Endpoint | Filter | Paginated |
|--------|-------------|--------|-----------|
| My Issues | `/rest/api/3/search/jql` | `assignee = currentUser() AND updated >= -2w` | Yes |
| Board Issues | `/rest/agile/1.0/board/{id}/issue` | `updated >= -2w` | Yes |
| Backlog | `/rest/agile/1.0/board/{id}/backlog` | None (full backlog) | Yes |
| Sprints | `/rest/agile/1.0/board/{id}/sprint` | All sprints | Yes |

## Diagnostic Tool

Run the diagnostic script to test API connectivity and permissions:

```bash
python jira_diagnostic.py
```

Tests authentication, REST API v2/v3, and Agile API endpoints.

## Troubleshooting

**Authentication Error:**
- Verify `ATLASSIAN_API_TOKEN` and `ATLASSIAN_EMAIL` are set correctly
- Check that your API token hasn't expired

**Permission Error:**
- Ensure you have access to the target project and board
- Verify your Jira permissions allow API access

**Sprint endpoint fails:**
- This is expected for Kanban boards — the tool gracefully skips sprint data

**Rate limiting:**
- The tool includes a 100ms throttle between paginated requests
- For very large backlogs, the fetch may take a few minutes
