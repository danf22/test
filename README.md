# **Introduction**

This repository contains scripts and configurations for automating GitHub Advanced Security (GHAS) workflows across multiple repositories. The key components include:

- **`deploy_script_main.py`**: Automates the deployment or update of CodeQL analysis workflows across repositories and pushes to the main branch directly
- **`deploy_script_branch.py`**: Automates the deployment or update of CodeQL analysis workflows across repositories. It creates a branch and opens a PR to be merged by repo owners or developers.
- **`repositoriestxt.txt`**: A text file listing the repositories targeted for CodeQL workflow deployment.
- **`codeql.yml`**: The CodeQL workflow configuration file used for security scanning.

# **Do not RUN deploy_script_main.py and deploy_script_branch.py together, use one!!**


These scripts simplify managing GitHub Actions workflows, ensuring consistency and scalability for organizations.

---

## **Getting Started**

> **Note**  
> All examples assume a Bash-like shell on a Unix-like operating system. Adjustments may be necessary for other platforms.

### **Prerequisites**

- **Python 3.7+** installed.
- A GitHub App with the following permissions:
  - Repository:
    - Actions: Read and Write
    - Contents: Read and Write
    - Metadata: Read
    - Pull Requests - Read and Write
    - Workflows - Read and Write
  - Organization:
    - Administration: Read and Write
    - Custom Properties - Read and Write
    
- Environment variables configured:
  - **`APP_ID`**: The ID of the GitHub App.
  - **`PRIVATE_KEY_PATH`**: Path to the GitHub App's private key (PEM format).
  - **`ORG_NAME`**: GitHub organization name.

---

### **Installation**

1. Clone this repository:

    ```bash
    git clone https://github.com/CodeQL-Global-Deploy.git
    cd CodeQL-Global-Deploy/src
    ```

2. Create and activate a virtual environment:

    ```bash
    python -m venv .venv
    source .venv/bin/activate
    ```

3. Install dependencies:

    ```bash
    pip install PyJWT PyGithub requests pyyaml
    ```

---

## **Usage**

### **1. Prepare Input Files**

- **`repositoriestxt.txt`**: List only the actual name of the repositories in the following format:

    ```
    vulnerable-food-app
    hotel-vulnerable
    vulnerable-ecommerce
    ```

- **`codeql-analysis.yml`**: Ensure the workflow file matches your organization’s security requirements.

### **2. Run the Deployment Script**

Execute the script to deploy or update the workflow in all repositories listed in `repositoriestxt.txt`:

```bash
python deploy_script_main.py repositoriestxt.txt codeql.yml
