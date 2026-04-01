#!/usr/bin/env python3
"""
Jira API Diagnostic Script
Tests different API endpoints to identify connectivity and permission issues.
"""

import os
import sys

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth


def test_endpoint(base_url, email, api_token, endpoint, params=None, api_version="3"):
    """Test a specific endpoint and print the result."""
    url = f"{base_url}/rest/api/{api_version}/{endpoint}"
    auth = HTTPBasicAuth(email, api_token)
    headers = {"Accept": "application/json", "Content-Type": "application/json"}

    print(f"\nTesting: {url}")
    print(f"Params: {params}")

    try:
        response = requests.get(
            url, auth=auth, headers=headers, params=params, timeout=10
        )
        print(f"Status Code: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            print(f"Success! Response keys: {list(data.keys())}")
            if "issues" in data:
                print(f"  Found {len(data['issues'])} issues")
            return True
        else:
            print(f"Error: {response.status_code}")
            print(f"Response: {response.text[:500]}")
            return False

    except Exception as e:
        print(f"Exception: {e}")
        return False


def main():
    load_dotenv()

    jira_base_url = os.getenv("JIRA_BASE_URL", "https://hebecom.atlassian.net")
    board_id = os.getenv("JIRA_BOARD_ID", "4863")
    api_token = os.getenv("ATLASSIAN_API_TOKEN")
    email = os.getenv("ATLASSIAN_EMAIL")

    if not api_token or not email:
        print(
            "ERROR: Please set ATLASSIAN_API_TOKEN and ATLASSIAN_EMAIL environment variables"
        )
        sys.exit(1)

    print("=" * 60)
    print("Jira API Diagnostic")
    print("=" * 60)
    print(f"Base URL: {jira_base_url}")
    print(f"Email: {email}")
    print(f"Board ID: {board_id}")

    # Test 1: User info
    print("\n" + "=" * 60)
    print("TEST 1: Get current user (myself endpoint)")
    print("=" * 60)
    test_endpoint(jira_base_url, email, api_token, "myself", api_version="3")

    # Test 2: Simple search with API v3
    print("\n" + "=" * 60)
    print("TEST 2: Search with API v3 (minimal fields)")
    print("=" * 60)
    params = {"jql": "assignee = currentUser()", "maxResults": 5, "fields": "summary"}
    test_endpoint(jira_base_url, email, api_token, "search", params, api_version="3")

    # Test 3: Search with API v2
    print("\n" + "=" * 60)
    print("TEST 3: Search with API v2 (minimal fields)")
    print("=" * 60)
    test_endpoint(jira_base_url, email, api_token, "search", params, api_version="2")

    # Test 4: Search with API latest
    print("\n" + "=" * 60)
    print("TEST 4: Search with API 'latest'")
    print("=" * 60)
    test_endpoint(
        jira_base_url, email, api_token, "search", params, api_version="latest"
    )

    # Test 5: Agile API board issues
    print("\n" + "=" * 60)
    print("TEST 5: Agile API - Board issues")
    print("=" * 60)
    board_url = f"{jira_base_url}/rest/agile/1.0/board/{board_id}/issue"
    auth = HTTPBasicAuth(email, api_token)
    headers = {"Accept": "application/json"}

    print(f"\nTesting: {board_url}")
    try:
        response = requests.get(
            board_url, auth=auth, headers=headers, params={"maxResults": 5}, timeout=10
        )
        print(f"Status Code: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            print(f"Success! Found {len(data.get('issues', []))} issues")
        else:
            print(f"Error: {response.status_code}")
            print(f"Response: {response.text[:500]}")
    except Exception as e:
        print(f"Exception: {e}")

    # Test 6: Agile API backlog
    print("\n" + "=" * 60)
    print("TEST 6: Agile API - Backlog issues")
    print("=" * 60)
    backlog_url = f"{jira_base_url}/rest/agile/1.0/board/{board_id}/backlog"
    print(f"\nTesting: {backlog_url}")
    try:
        response = requests.get(
            backlog_url, auth=auth, headers=headers, params={"maxResults": 5}, timeout=10
        )
        print(f"Status Code: {response.status_code}")

        if response.status_code == 200:
            data = response.json()
            print(f"Success! Found {len(data.get('issues', []))} issues (total: {data.get('total', '?')})")
        else:
            print(f"Error: {response.status_code}")
            print(f"Response: {response.text[:500]}")
    except Exception as e:
        print(f"Exception: {e}")

    print("\n" + "=" * 60)
    print("Diagnostic complete")
    print("=" * 60)


if __name__ == "__main__":
    main()
