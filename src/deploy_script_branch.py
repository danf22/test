import os
import time
import jwt
import requests
from datetime import datetime
from github import Github
from concurrent.futures import ThreadPoolExecutor
import logging
import csv

# Environment variables
APP_ID = os.getenv('APP_ID')
PRIVATE_KEY_PATH = os.getenv('PRIVATE_KEY_PATH')
ORG_NAME = os.getenv('ORG_NAME')

# Generate timestamp for log file names
timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
DEBUG_INFO_LOG_FILE = f"debug_info_logs_{timestamp}.csv"
WARN_CRITICAL_LOG_FILE = f"warn_critical_logs_{timestamp}.csv"

# Setup logging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# CSV Log Writers
def setup_csv_logger(file_name, fieldnames):
    file = open(file_name, mode='w', newline='', encoding='utf-8')
    writer = csv.DictWriter(file, fieldnames=fieldnames)
    writer.writeheader()
    return file, writer


debug_info_file, debug_info_writer = setup_csv_logger(
    DEBUG_INFO_LOG_FILE, fieldnames=["Timestamp", "S/N", "Repo Name", "Logs"]
)
warn_critical_file, warn_critical_writer = setup_csv_logger(
    WARN_CRITICAL_LOG_FILE, fieldnames=["Timestamp", "S/N", "Repo Name", "Logs"]
)


def validate_env_vars():
    if not APP_ID or not PRIVATE_KEY_PATH or not ORG_NAME:
        raise ValueError("Environment variables APP_ID, PRIVATE_KEY_PATH, and ORG_NAME must be set.")


def generate_jwt(app_id, private_key_path):
    with open(private_key_path, 'r') as key_file:
        private_key = key_file.read()
    now = int(time.time())
    payload = {
        'iat': now,
        'exp': now + (10 * 60),
        'iss': app_id
    }
    return jwt.encode(payload, private_key, algorithm='RS256')


def get_installation_id(jwt_token, org_name):
    headers = {
        "Authorization": f"Bearer {jwt_token}",
        "Accept": "application/vnd.github+json"
    }
    url = "https://api.github.com/app/installations"
    response = requests.get(url, headers=headers)
    response.raise_for_status()
    installations = response.json()
    for installation in installations:
        if installation["account"]["login"] == org_name:
            return installation["id"]
    raise ValueError(f"No installation found for organization: {org_name}")


def get_installation_token(jwt_token, installation_id):
    headers = {
        "Authorization": f"Bearer {jwt_token}",
        "Accept": "application/vnd.github+json"
    }
    url = f"https://api.github.com/app/installations/{installation_id}/access_tokens"
    response = requests.post(url, headers=headers)
    response.raise_for_status()
    return response.json()["token"]


def load_repositories(file_path, org_name):
    try:
        with open(file_path, 'r') as f:
            # Prepend ORG_NAME to each repo name
            return [f"{org_name}/{line.strip()}" for line in f if line.strip()]
    except FileNotFoundError:
        raise ValueError(f"File {file_path} not found.")


def load_workflow(file_path):
    try:
        with open(file_path, 'r') as f:
            return f.read()
    except FileNotFoundError:
        raise ValueError(f"Workflow file {file_path} not found.")


def log_to_csv(writer, repo_name, message, serial_number):
    writer.writerow({
        "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "S/N": serial_number,
        "Repo Name": repo_name,
        "Logs": message
    })


def check_rate_limit(github_client):
    rate_limit = github_client.get_rate_limit().core
    remaining = rate_limit.remaining
    reset_time = rate_limit.reset.timestamp()
    current_time = time.time()

    if remaining < 100:
        wait_time = reset_time - current_time
        if wait_time > 0:
            logger.warning(f"Approaching rate limit. Pausing for {int(wait_time)} seconds.")
            time.sleep(wait_time)


def generate_branch_name(base_name="add-codeql-analysis-workflow"):
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    return f"{base_name}-{timestamp}"


def process_repo(repo_name, g, workflow_content, index):
    try:
        check_rate_limit(g)
        repo = g.get_repo(repo_name)
        default_branch = repo.default_branch  # Dynamically fetch default branch
        branch_name = generate_branch_name()

        # Check if the branch already exists
        check_rate_limit(g)
        branches = [branch.name for branch in repo.get_branches()]
        if branch_name not in branches:
            default_ref = repo.get_branch(default_branch)
            repo.create_git_ref(ref=f"refs/heads/{branch_name}", sha=default_ref.commit.sha)

        try:
            check_rate_limit(g)
            contents = repo.get_contents(".github/workflows/codeql-analysis.yml", ref=branch_name)
            repo.update_file(
                contents.path,
                "Update security scan workflow",
                workflow_content,
                contents.sha,
                branch=branch_name,
            )
            logger.info(f"Updated workflow in {repo_name} on branch {branch_name}")
            log_to_csv(debug_info_writer, repo_name, "Updated workflow.", index)
        except Exception as update_error:
            repo.create_file(
                ".github/workflows/codeql-analysis.yml",
                "Add security scan workflow",
                workflow_content,
                branch=branch_name,
            )
            logger.info(f"Added workflow to {repo_name} on branch {branch_name}")
            log_to_csv(debug_info_writer, repo_name, "Added workflow.", index)

        try:
            check_rate_limit(g)
            repo.create_pull(
                title="Add CodeQL Analysis Workflow",
                body="This PR adds the CodeQL analysis workflow.",
                head=branch_name,
                base=default_branch,  # Use default branch for PR base
            )
            logger.info(f"Created PR for {repo_name} from {branch_name} to {default_branch}")
            log_to_csv(debug_info_writer, repo_name, "Created pull request.", index)
        except Exception as pr_error:
            logger.warning(f"Failed to create PR for {repo_name}: {pr_error}")
            log_to_csv(warn_critical_writer, repo_name, f"Failed to create PR: {pr_error}", index)

    except Exception as e:
        logger.warning(f"Failed to process {repo_name}: {e}")
        log_to_csv(warn_critical_writer, repo_name, f"Processing failed: {e}", index)


def deploy_workflow(repo_file, workflow_file):
    validate_env_vars()
    jwt_token = generate_jwt(APP_ID, PRIVATE_KEY_PATH)
    installation_id = get_installation_id(jwt_token, ORG_NAME)
    installation_token = get_installation_token(jwt_token, installation_id)

    g = Github(installation_token)
    repos = load_repositories(repo_file, ORG_NAME)  # Pass ORG_NAME here
    workflow_content = load_workflow(workflow_file)

    with ThreadPoolExecutor(max_workers=10) as executor:
        for index, repo_name in enumerate(repos, start=1):
            executor.submit(process_repo, repo_name, g, workflow_content, index)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3:
        print("Usage: python deploy_script_branch.py <repositories_file> <workflow_file>")
        sys.exit(1)

    repo_file = sys.argv[1]
    workflow_file = sys.argv[2]

    try:
        deploy_workflow(repo_file, workflow_file)
    finally:
        debug_info_file.close()
        warn_critical_file.close()
