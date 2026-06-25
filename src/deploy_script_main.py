import os
import time
import jwt
import requests
import csv
from datetime import datetime
from github import Github
from concurrent.futures import ThreadPoolExecutor
import logging

# Environment variables
APP_ID = os.getenv('APP_ID')
PRIVATE_KEY_PATH = os.getenv('PRIVATE_KEY_PATH')
ORG_NAME = os.getenv('ORG_NAME')

# Generate timestamp for log file names
timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
DEBUG_INFO_LOG_FILE = f'debug_info_log_{timestamp}.csv'
WARN_CRITICAL_LOG_FILE = f'warn_critical_log_{timestamp}.csv'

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

# Validate environment variables
def validate_env_vars():
    if not APP_ID or not PRIVATE_KEY_PATH or not ORG_NAME:
        raise ValueError("Environment variables APP_ID, PRIVATE_KEY_PATH, and ORG_NAME must be set.")

# Generate JWT for GitHub App authentication
def generate_jwt(app_id, private_key_path):
    with open(private_key_path, 'r') as key_file:
        private_key = key_file.read()

    now = int(time.time())
    payload = {
        'iat': now,          # Issued at time
        'exp': now + (10 * 60),  # Expiration time (10 minutes)
        'iss': app_id        # GitHub App ID
    }
    return jwt.encode(payload, private_key, algorithm='RS256')

# Get installation ID for the organization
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

# Get installation token for the GitHub App
def get_installation_token(jwt_token, installation_id):
    headers = {
        "Authorization": f"Bearer {jwt_token}",
        "Accept": "application/vnd.github+json"
    }
    url = f"https://api.github.com/app/installations/{installation_id}/access_tokens"
    response = requests.post(url, headers=headers)
    response.raise_for_status()
    return response.json()["token"]

# Load repository names from a file and prepend ORG_NAME
def load_repositories(file_path, org_name):
    try:
        with open(file_path, 'r') as f:
            # Prepend ORG_NAME to each repo name
            return [f"{org_name}/{line.strip()}" for line in f if line.strip()]
    except FileNotFoundError:
        raise ValueError(f"File {file_path} not found.")

# Load workflow file content
def load_workflow(file_path):
    try:
        with open(file_path, 'r') as f:
            return f.read()
    except FileNotFoundError:
        raise ValueError(f"Workflow file {file_path} not found.")

# Log messages to CSV
def log_to_csv(writer, repo_name, message, serial_number):
    writer.writerow({
        "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "S/N": serial_number,
        "Repo Name": repo_name,
        "Logs": message
    })

# Check GitHub API rate limit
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

# Process a single repository (add or update workflow)
def process_repo(repo_name, g, workflow_content, index):
    try:
        check_rate_limit(g)
        repo = g.get_repo(repo_name)
        default_branch = repo.default_branch  # Fetch the default branch dynamically

        # Ensure the `.github` folder exists
        try:
            repo.get_contents(".github")
        except:
            # Create a dummy file in `.github` to ensure the folder exists
            repo.create_file(
                ".github/.placeholder",
                "Create .github folder",
                "",
                branch=default_branch,
            )
            log_message = f"Created `.github` folder in {repo_name} on branch {default_branch}"
            logger.info(log_message)
            log_to_csv(debug_info_writer, repo_name, log_message, index)

        # Ensure the `workflows` folder exists inside `.github`
        try:
            repo.get_contents(".github/workflows")
        except:
            # Create a dummy file in `.github/workflows` to ensure the folder exists
            repo.create_file(
                ".github/workflows/.placeholder",
                "Create .github/workflows folder",
                "",
                branch=default_branch,
            )
            log_message = f"Created `.github/workflows` folder in {repo_name} on branch {default_branch}"
            logger.info(log_message)
            log_to_csv(debug_info_writer, repo_name, log_message, index)

        # Now create or update the workflow file
        try:
            # Check if the workflow file already exists
            contents = repo.get_contents(".github/workflows/codeql-analysis.yml", ref=default_branch)
            repo.update_file(
                contents.path,
                "Update CodeQL analysis workflow",
                workflow_content,
                contents.sha,
                branch=default_branch,
            )
            log_message = f"Updated workflow in {repo_name} on branch {default_branch}"
            logger.info(log_message)
            log_to_csv(debug_info_writer, repo_name, log_message, index)
        except Exception as update_error:
            # File does not exist; create the file
            repo.create_file(
                ".github/workflows/codeql-analysis.yml",
                "Add CodeQL analysis workflow",
                workflow_content,
                branch=default_branch,
            )
            log_message = f"Added workflow to {repo_name} on branch {default_branch}"
            logger.info(log_message)
            log_to_csv(debug_info_writer, repo_name, log_message, index)
    except Exception as e:
        log_message = f"Failed to process {repo_name}: {e}"
        logger.warning(log_message)
        log_to_csv(warn_critical_writer, repo_name, log_message, index)

# Deploy workflows using concurrency
def deploy_workflow(repo_file, workflow_file):
    validate_env_vars()

    # Generate JWT and tokens
    jwt_token = generate_jwt(APP_ID, PRIVATE_KEY_PATH)
    installation_id = get_installation_id(jwt_token, ORG_NAME)
    installation_token = get_installation_token(jwt_token, installation_id)

    # Authenticate with GitHub API
    g = Github(installation_token)
    repos = load_repositories(repo_file, ORG_NAME)  # Pass ORG_NAME here
    workflow_content = load_workflow(workflow_file)

    # Process repositories concurrently
    with ThreadPoolExecutor(max_workers=10) as executor:
        for index, repo_name in enumerate(repos, start=1):
            executor.submit(process_repo, repo_name, g, workflow_content, index)

# Main function to run the script
if __name__ == "__main__":
    import sys
    if len(sys.argv) != 3:
        print("Usage: python deploy_script.py <repositories_file> <workflow_file>")
        sys.exit(1)

    repo_file = sys.argv[1]
    workflow_file = sys.argv[2]

    try:
        deploy_workflow(repo_file, workflow_file)
    finally:
        # Close the CSV files
        debug_info_file.close()
        warn_critical_file.close()
        
