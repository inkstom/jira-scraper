#!/usr/bin/env python3
"""
Jira Standup Export Tool

Fetches tickets assigned to the user, board issues, full backlog, and sprint info,
then exports them to markdown reports and raw JSON files.
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

logger = logging.getLogger(__name__)

# Fields to request from Jira for each issue
DEFAULT_FIELDS = (
    "summary,status,priority,assignee,updated,created,issuetype,"
    "description,labels,fixVersions,components,reporter,resolution,"
    "duedate,sprint,parent,customfield_10016,comment"
)


class JiraClient:
    """Client for interacting with Jira Cloud REST and Agile APIs."""

    def __init__(self, base_url: str, email: str, api_token: str):
        self.base_url = base_url.rstrip("/")
        self.auth = HTTPBasicAuth(email, api_token)
        self.headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    def _make_request(
        self, endpoint: str, params: Optional[Dict] = None, api_version: str = "3"
    ) -> Dict[str, Any]:
        """Make a GET request to the Jira REST API."""
        url = f"{self.base_url}/rest/api/{api_version}/{endpoint}"
        try:
            response = requests.get(
                url, auth=self.auth, headers=self.headers, params=params, timeout=30
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as e:
            logger.error("HTTP Error: %s | URL: %s | Response: %s", e, url, response.text)
            raise

    def _make_agile_request(
        self, endpoint: str, params: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """Make a GET request to the Jira Agile API."""
        url = f"{self.base_url}/rest/agile/1.0/{endpoint}"
        try:
            response = requests.get(
                url, auth=self.auth, headers=self.headers, params=params, timeout=30
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.HTTPError as e:
            logger.error("HTTP Error: %s | URL: %s", e, url)
            if hasattr(e, "response") and e.response is not None:
                logger.error("Response: %s", e.response.text)
            raise

    def _paginate_issues(
        self,
        fetch_page: Callable[[int, int], Dict[str, Any]],
        page_size: int = 100,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Paginate through all results from a Jira API endpoint.

        Args:
            fetch_page: Function that takes (start_at, page_size) and returns a response dict.
            page_size: Number of results per page.

        Returns:
            Tuple of (all_issues, raw_responses).
        """
        all_issues: List[Dict[str, Any]] = []
        raw_responses: List[Dict[str, Any]] = []
        start_at = 0

        while True:
            data = fetch_page(start_at, page_size)
            raw_responses.append(data)
            issues = data.get("issues", [])
            all_issues.extend(issues)

            total = data.get("total", len(issues))
            start_at += len(issues)
            logger.debug("Fetched %d/%d issues", start_at, total)

            if start_at >= total or len(issues) == 0:
                break
            time.sleep(0.1)  # Throttle to respect rate limits

        return all_issues, raw_responses

    def get_current_user(self) -> Dict[str, Any]:
        """Get information about the current authenticated user."""
        return self._make_request("myself")

    def get_my_issues(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Get issues assigned to the current user (updated in the last 2 weeks).

        Returns:
            Tuple of (issues, raw_responses).
        """
        def fetch_page(start_at: int, page_size: int) -> Dict[str, Any]:
            return self._make_request(
                "search/jql",
                params={
                    "jql": "assignee = currentUser() AND updated >= -2w ORDER BY updated DESC",
                    "maxResults": page_size,
                    "startAt": start_at,
                    "fields": DEFAULT_FIELDS,
                },
                api_version="3",
            )

        return self._paginate_issues(fetch_page)

    def get_board_issues(
        self, board_id: int
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Get issues from a specific board (updated in the last 2 weeks).

        Returns:
            Tuple of (issues, raw_responses).
        """
        def fetch_page(start_at: int, page_size: int) -> Dict[str, Any]:
            return self._make_agile_request(
                f"board/{board_id}/issue",
                params={
                    "maxResults": page_size,
                    "startAt": start_at,
                    "fields": DEFAULT_FIELDS,
                    "jql": "updated >= -2w",
                },
            )

        return self._paginate_issues(fetch_page)

    def get_backlog_issues(
        self, board_id: int
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Get ALL issues from a board's backlog (no time filter, fully paginated).

        Returns:
            Tuple of (issues, raw_responses).
        """
        def fetch_page(start_at: int, page_size: int) -> Dict[str, Any]:
            return self._make_agile_request(
                f"board/{board_id}/backlog",
                params={
                    "maxResults": page_size,
                    "startAt": start_at,
                    "fields": DEFAULT_FIELDS,
                },
            )

        return self._paginate_issues(fetch_page)

    def get_sprints(
        self, board_id: int
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Get all sprints for a board.

        Returns:
            Tuple of (sprints, raw_responses).
        """
        all_sprints: List[Dict[str, Any]] = []
        raw_responses: List[Dict[str, Any]] = []
        start_at = 0

        while True:
            data = self._make_agile_request(
                f"board/{board_id}/sprint",
                params={"startAt": start_at, "maxResults": 50},
            )
            raw_responses.append(data)
            sprints = data.get("values", [])
            all_sprints.extend(sprints)

            if data.get("isLast", True) or len(sprints) == 0:
                break
            start_at += len(sprints)
            time.sleep(0.1)

        return all_sprints, raw_responses


class MarkdownFormatter:
    """Formats Jira issues into markdown."""

    OPEN_STATUSES = {
        "sprint work",
        "blocked",
        "in progress",
        "to do",
        "open",
        "reopened",
        "ready for review",
        "in review",
    }

    @staticmethod
    def extract_text_from_adf(adf_content: Any) -> str:
        """Extract plain text from Atlassian Document Format (ADF)."""
        if not adf_content:
            return ""
        if isinstance(adf_content, str):
            return adf_content
        if not isinstance(adf_content, dict):
            return str(adf_content)

        text_parts: List[str] = []

        def extract_recursive(node: Any) -> None:
            if isinstance(node, dict):
                if node.get("type") == "text":
                    text_parts.append(node.get("text", ""))
                elif node.get("type") == "hardBreak":
                    text_parts.append("\n")
                if "content" in node:
                    for child in node["content"]:
                        extract_recursive(child)
            elif isinstance(node, list):
                for item in node:
                    extract_recursive(item)

        extract_recursive(adf_content)
        return " ".join(text_parts).strip()

    @staticmethod
    def format_issue(issue: Dict[str, Any], base_url: str) -> str:
        """Format a single issue as markdown."""
        fields = issue.get("fields", {})
        key = issue.get("key", "N/A")
        summary = fields.get("summary", "No summary")

        status = fields.get("status")
        status_name = status.get("name", "Unknown") if status else "Unknown"

        priority = fields.get("priority")
        priority_name = priority.get("name", "None") if priority else "None"

        issue_type = fields.get("issuetype")
        issue_type_name = issue_type.get("name", "Task") if issue_type else "Task"

        assignee = fields.get("assignee")
        assignee_name = assignee.get("displayName", "Unassigned") if assignee else "Unassigned"

        reporter = fields.get("reporter")
        reporter_name = reporter.get("displayName", "Unknown") if reporter else "Unknown"

        # Dates
        updated = fields.get("updated", "")
        updated_str = "N/A"
        if updated:
            updated_date = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            updated_str = updated_date.strftime("%Y-%m-%d %H:%M")

        created = fields.get("created", "")
        created_str = "N/A"
        if created:
            created_date = datetime.fromisoformat(created.replace("Z", "+00:00"))
            created_str = created_date.strftime("%Y-%m-%d")

        duedate = fields.get("duedate") or None
        labels = fields.get("labels", [])
        components = fields.get("components", [])
        fix_versions = fields.get("fixVersions", [])

        resolution = fields.get("resolution")
        resolution_name = resolution.get("name", "Unresolved") if resolution else "Unresolved"

        # New fields
        sprint = fields.get("sprint")
        sprint_name = sprint.get("name", "") if isinstance(sprint, dict) else ""

        story_points = fields.get("customfield_10016")

        parent = fields.get("parent")
        parent_key = parent.get("key", "") if isinstance(parent, dict) else ""
        parent_summary = ""
        if isinstance(parent, dict):
            parent_fields = parent.get("fields", {})
            parent_summary = parent_fields.get("summary", "") if isinstance(parent_fields, dict) else ""

        comment_data = fields.get("comment")
        comment_count = 0
        if isinstance(comment_data, dict):
            comment_count = comment_data.get("total", len(comment_data.get("comments", [])))

        # Description
        description = fields.get("description", "")
        if isinstance(description, dict):
            description_text = MarkdownFormatter.extract_text_from_adf(description)
        else:
            description_text = str(description) if description else ""

        issue_url = f"{base_url}/browse/{key}"

        # Build markdown
        md = f"**[{key}]({issue_url})** - {summary}\n"
        md += f"- **Type:** {issue_type_name} | **Priority:** {priority_name} | **Status:** {status_name}\n"
        md += f"- **Assignee:** {assignee_name}\n"

        if reporter_name != "Unknown":
            md += f"- **Reporter:** {reporter_name}\n"
        if resolution_name != "Unresolved":
            md += f"- **Resolution:** {resolution_name}\n"
        if sprint_name:
            md += f"- **Sprint:** {sprint_name}\n"
        if story_points is not None:
            md += f"- **Story Points:** {story_points}\n"
        if parent_key:
            parent_url = f"{base_url}/browse/{parent_key}"
            label = f"[{parent_key}]({parent_url})"
            if parent_summary:
                label += f" - {parent_summary}"
            md += f"- **Parent:** {label}\n"
        if duedate:
            md += f"- **Due Date:** {duedate}\n"
        if labels:
            md += f"- **Labels:** {', '.join(labels)}\n"
        if components:
            md += f"- **Components:** {', '.join(c.get('name', '') for c in components)}\n"
        if fix_versions:
            md += f"- **Fix Versions:** {', '.join(v.get('name', '') for v in fix_versions)}\n"
        if comment_count > 0:
            md += f"- **Comments:** {comment_count}\n"

        md += f"- **Created:** {created_str} | **Last Updated:** {updated_str}\n"

        if description_text:
            md += "- **Description:**\n```\n"
            md += f"{description_text}\n"
            md += "```\n"

        md += "\n"
        return md

    @staticmethod
    def categorize_issues(
        issues: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Split issues into (open, closed) based on status name."""
        open_issues: List[Dict[str, Any]] = []
        closed_issues: List[Dict[str, Any]] = []

        for issue in issues:
            fields = issue.get("fields", {})
            status = fields.get("status")
            status_name = status.get("name", "").lower() if status else ""

            if status_name in MarkdownFormatter.OPEN_STATUSES:
                open_issues.append(issue)
            else:
                closed_issues.append(issue)

        return open_issues, closed_issues

    @staticmethod
    def _format_section(
        title: str,
        emoji: str,
        issues: List[Dict[str, Any]],
        base_url: str,
        empty_msg: str,
    ) -> str:
        """Format a section of issues grouped by update date."""
        md = f"### {emoji} {title} ({len(issues)})\n\n"

        if not issues:
            md += f"*{empty_msg}*\n\n"
            return md

        by_date: Dict[str, List[Dict[str, Any]]] = {}
        for issue in issues:
            fields = issue.get("fields", {})
            updated = fields.get("updated", "")
            if updated:
                updated_date = datetime.fromisoformat(updated.replace("Z", "+00:00"))
                date_key = updated_date.strftime("%Y-%m-%d")
            else:
                date_key = "Unknown Date"
            by_date.setdefault(date_key, []).append(issue)

        for date_key in sorted(by_date.keys(), reverse=True):
            md += f"\n#### {date_key}\n\n"
            for issue in by_date[date_key]:
                md += MarkdownFormatter.format_issue(issue, base_url)

        return md

    @staticmethod
    def format_issues_by_date(
        my_issues: List[Dict[str, Any]],
        board_issues: List[Dict[str, Any]],
        backlog_issues: List[Dict[str, Any]],
        sprints: List[Dict[str, Any]],
        base_url: str,
    ) -> str:
        """Format all issues into a complete markdown report."""
        now = datetime.now()
        md = f"# Jira Standup Export\n"
        md += f"**Generated:** {now.strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        md += "---\n\n"

        # Sprint summary
        if sprints:
            active = [s for s in sprints if s.get("state") == "active"]
            future = [s for s in sprints if s.get("state") == "future"]

            if active or future:
                md += "## Sprints\n\n"
                for s in active:
                    start = s.get("startDate", "?")[:10] if s.get("startDate") else "?"
                    end = s.get("endDate", "?")[:10] if s.get("endDate") else "?"
                    md += f"- **{s.get('name', 'Unknown')}** (Active: {start} to {end})\n"
                for s in future:
                    md += f"- {s.get('name', 'Unknown')} (Future)\n"
                md += "\n---\n\n"

        # Issue sections
        sections = [
            ("My Assigned Issues", my_issues),
            ("Board Issues", board_issues),
            ("Backlog Issues", backlog_issues),
        ]

        for section_title, issues in sections:
            open_issues, closed_issues = MarkdownFormatter.categorize_issues(issues)
            md += f"## {section_title} ({len(issues)} total)\n\n"
            md += MarkdownFormatter._format_section(
                "Open Issues", "\U0001f7e2", open_issues, base_url,
                f"No open {section_title.lower()}.",
            )
            md += MarkdownFormatter._format_section(
                "Closed/Done Issues", "\U0001f534", closed_issues, base_url,
                f"No closed {section_title.lower()}.",
            )
            md += "\n---\n\n"

        return md


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Jira Standup Export Tool — fetch issues and export to markdown + JSON"
    )
    parser.add_argument("--base-url", default=None, help="Jira base URL (overrides JIRA_BASE_URL env var)")
    parser.add_argument("--board-id", type=int, default=None, help="Board ID (overrides JIRA_BOARD_ID env var)")
    parser.add_argument("--output-dir", default=None, help="Output directory (overrides OUTPUT_DIR env var)")
    parser.add_argument("--no-backlog", action="store_true", help="Skip backlog fetch")
    parser.add_argument("--no-raw", action="store_true", help="Skip raw JSON output")
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable debug logging")
    return parser.parse_args()


def main() -> None:
    load_dotenv()
    args = parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    # Resolve configuration: CLI > env var > default
    jira_base_url = args.base_url or os.getenv("JIRA_BASE_URL", "https://hebecom.atlassian.net")
    board_id = args.board_id or int(os.getenv("JIRA_BOARD_ID", "4863"))
    output_base = Path(args.output_dir or os.getenv("OUTPUT_DIR", "./output"))

    api_token = os.getenv("ATLASSIAN_API_TOKEN")
    email = os.getenv("ATLASSIAN_EMAIL")

    if not api_token:
        logger.error("ATLASSIAN_API_TOKEN environment variable not set")
        sys.exit(1)
    if not email:
        logger.error("ATLASSIAN_EMAIL environment variable not set")
        sys.exit(1)

    try:
        # Initialize client
        logger.info("Connecting to Jira at %s...", jira_base_url)
        client = JiraClient(jira_base_url, email, api_token)

        user = client.get_current_user()
        logger.info(
            "Authenticated as: %s (%s)",
            user.get("displayName", "Unknown"),
            user.get("emailAddress", "N/A"),
        )

        # Fetch data
        logger.info("Fetching assigned issues...")
        my_issues, my_issues_raw = client.get_my_issues()
        logger.info("Found %d assigned issues", len(my_issues))

        logger.info("Fetching board %d issues...", board_id)
        board_issues, board_issues_raw = client.get_board_issues(board_id)
        logger.info("Found %d board issues", len(board_issues))

        backlog_issues: List[Dict[str, Any]] = []
        backlog_issues_raw: List[Dict[str, Any]] = []
        if not args.no_backlog:
            logger.info("Fetching full backlog from board %d...", board_id)
            backlog_issues, backlog_issues_raw = client.get_backlog_issues(board_id)
            logger.info("Found %d backlog issues", len(backlog_issues))

        sprints: List[Dict[str, Any]] = []
        sprints_raw: List[Dict[str, Any]] = []
        try:
            logger.info("Fetching sprints for board %d...", board_id)
            sprints, sprints_raw = client.get_sprints(board_id)
            logger.info("Found %d sprints", len(sprints))
        except requests.exceptions.HTTPError:
            logger.warning("Could not fetch sprints (board may be Kanban). Skipping.")

        # Prepare output directories
        today = datetime.now().strftime("%Y-%m-%d")
        reports_dir = output_base / "reports"
        reports_dir.mkdir(parents=True, exist_ok=True)

        # Save raw JSON
        if not args.no_raw:
            raw_dir = output_base / "raw" / today
            raw_dir.mkdir(parents=True, exist_ok=True)

            (raw_dir / "my_issues.json").write_text(
                json.dumps(my_issues_raw, indent=2, default=str), encoding="utf-8"
            )
            (raw_dir / "board_issues.json").write_text(
                json.dumps(board_issues_raw, indent=2, default=str), encoding="utf-8"
            )
            if backlog_issues_raw:
                (raw_dir / "backlog_issues.json").write_text(
                    json.dumps(backlog_issues_raw, indent=2, default=str), encoding="utf-8"
                )
            if sprints_raw:
                (raw_dir / "sprints.json").write_text(
                    json.dumps(sprints_raw, indent=2, default=str), encoding="utf-8"
                )
            logger.info("Raw JSON saved to %s", raw_dir)

        # Generate and save markdown report
        markdown_content = MarkdownFormatter.format_issues_by_date(
            my_issues, board_issues, backlog_issues, sprints, jira_base_url
        )
        report_file = reports_dir / f"jira-standup-{today}.md"
        report_file.write_text(markdown_content, encoding="utf-8")

        logger.info("Report saved to %s", report_file)
        logger.info(
            "Summary: %d assigned | %d board | %d backlog | %d sprints",
            len(my_issues),
            len(board_issues),
            len(backlog_issues),
            len(sprints),
        )

    except requests.RequestException as e:
        logger.error("Failed to communicate with Jira: %s", e)
        sys.exit(1)
    except Exception as e:
        logger.error("Unexpected error: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
