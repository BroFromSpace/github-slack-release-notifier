from http import HTTPMethod, HTTPStatus
import json
from typing import Final, Iterable
from flask import Flask, Response, make_response, request
from github import Github, Auth
from github.PullRequest import PullRequest
from slack_sdk import WebClient, WebhookClient
import threading

GITHUB_TO_SLACK_USER_MAPPING: Final[dict[str, str]] = {
    "BroFromSpace": "U08CX6TBXU7",
}


auth = Auth.Token(GITHUB_API_TOKEN)
github = Github(auth=auth)
slack = WebClient(token=SLACK_BOT_TOKEN)


def get_github_pr() -> PullRequest | None:
    repo = github.get_repo(GITHUB_REPO_NAME)
    pulls = repo.get_pulls(state="open", base="main", direction="main")

    try:
        return next(
            pr for pr in pulls if [l.name for l in pr.labels if l.name == "Release"]
        )
    except StopIteration:
        return None


def get_github_usernames(pr: PullRequest) -> set[str]:
    commits = pr.get_commits()
    contributors: set[str] = set()
    for commit in commits:
        contributors.add(commit.author.login)
        contributors.add(commit.committer.login)

    return contributors


def map_github_to_slack_usernames(github_usernames: Iterable[str]) -> set[str]:
    slack_usernames: set[str] = set()
    for username in github_usernames:
        slack_username = GITHUB_TO_SLACK_USER_MAPPING.get(username)
        if slack_username:
            slack_usernames.add(slack_username)
        else:
            print(f"No mapping found for GitHub user: {username}")
    return slack_usernames


def handle_ready_for_release_command() -> Response:
    payload = request.form
    text = payload.get("text", None)
    text = text or "Ready for release?"
    response_url = payload.get("response_url")
    thread = threading.Thread(
        target=process_and_send_final_message, args=(text, response_url)
    )
    thread.start()
    return make_response("", HTTPStatus.OK)


def handle_interactive_actions() -> Response:
    payload = json.loads(request.form.get("payload", "{}"))
    action_id = payload["actions"][0]["action_id"]
    response_url = payload["response_url"]

    webhook = WebhookClient(response_url)

    if action_id == "send":
        webhook.send(
            text=payload["actions"][0]["value"],
            response_type="in_channel",
            delete_original=True,
        )
    elif action_id == "cancel":
        webhook.send(
            delete_original=True,
        )

    return make_response("", HTTPStatus.OK)


def process_and_send_final_message(text: str, response_url: str):
    webhook = WebhookClient(response_url)
    try:
        github_pr = get_github_pr()
        if not github_pr:
            webhook.send(
                response_type="ephemeral",
                text="No open pull request found with 'Release' label.",
                replace_original=True,
            )
            return

        github_usernames = get_github_usernames(pr=github_pr)
        if not github_usernames:
            webhook.send(
                response_type="ephemeral",
                text="No contributors found.",
                replace_original=True,
            )
            return

        slack_usernames = map_github_to_slack_usernames(github_usernames)
        if not slack_usernames:
            webhook.send(
                response_type="ephemeral",
                text="No Slack usernames found for contributors.",
                replace_original=True,
            )
            return

        message = f"{text} --> {github_pr.html_url}\n{''.join((f'<@{username}>' for username in slack_usernames))}"

        webhook.send(
            replace_original=True,
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f">>> {message}",
                    },
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": "Send",
                            },
                            "style": "primary",
                            "action_id": "send",
                            "value": message,
                        },
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": "Cancel",
                            },
                            "style": "danger",
                            "action_id": "cancel",
                        },
                    ],
                },
            ],
        )
    except Exception as e:
        webhook.send(
            response_type="ephemeral",
            text=f"Error processing request: {str(e)}",
            replace_original=True,
        )


def create_app() -> Flask:
    app = Flask(__name__)

    app.add_url_rule(
        "/commands/ready-for-release",
        endpoint="ready_for_release",
        view_func=handle_ready_for_release_command,
        methods=[HTTPMethod.POST],
    )

    app.add_url_rule(
        "/interactions",
        endpoint="interactions",
        view_func=handle_interactive_actions,
        methods=[HTTPMethod.POST],
    )

    return app
