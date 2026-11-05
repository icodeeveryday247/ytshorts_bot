"""One-command deployment script to Hugging Face Spaces."""
import os
import sys
from pathlib import Path
from huggingface_hub import HfApi, create_repo

def deploy(username: str = "", token: str = "", space_name: str = "shorts-studio", private: bool = True):
    api = HfApi(token=token)
    if not username:
        user_info = api.whoami()
        username = user_info.get("name")
        print(f"Auto-detected Hugging Face username: {username}")

    repo_id = f"{username}/{space_name}"

    print(f"1. Creating Space '{repo_id}' (Docker SDK, Private: {private})...")
    create_repo(
        repo_id=repo_id,
        token=token,
        repo_type="space",
        space_sdk="docker",
        private=private,
        exist_ok=True
    )

    subdomain = f"{username.lower()}-{space_name.lower().replace('_', '-')}"
    space_url = f"https://{subdomain}.hf.space"
    repo_url = f"https://huggingface.co/spaces/{repo_id}"

    print("2. Uploading project files & Dockerfile...")
    api.upload_folder(
        folder_path=".",
        repo_id=repo_id,
        repo_type="space",
        token=token,
        ignore_patterns=[
            "work/**", "__pycache__/**", "*.pyc", ".env", "*.log", ".git/**", "*.mp4",
            "youtube_token.json", "client_secret.json", "*.exe", "*.zip",
            "downloads/**", "temp/**", "outputs/**", "claude_shorts_bot/**"
        ]
    )

    print("3. Configuring Space secrets & API credentials...")
    import config
    secrets = {
        "TELEGRAM_BOT_TOKEN": config.TELEGRAM_BOT_TOKEN,
        "GEMINI_API_KEY": config.GEMINI_API_KEY,
        "DEFAULT_WATERMARK": config.DEFAULT_WATERMARK,
        "WEBAPP_URL": space_url,
        "COBALT_API_URL": config.COBALT_API_URL,
        "ALLOWED_USER_IDS": ",".join(str(x) for x in config.ALLOWED_USER_IDS) if config.ALLOWED_USER_IDS else ""
    }

    if config.YOUTUBE_TOKEN_FILE.exists():
        secrets["YOUTUBE_TOKEN_JSON"] = config.YOUTUBE_TOKEN_FILE.read_text(encoding="utf-8")
    if config.YOUTUBE_CLIENT_SECRET_FILE.exists():
        secrets["YOUTUBE_CLIENT_SECRET_JSON"] = config.YOUTUBE_CLIENT_SECRET_FILE.read_text(encoding="utf-8")

    for k, v in secrets.items():
        if v:
            try:
                api.add_space_secret(repo_id=repo_id, key=k, value=str(v))
                print(f" - Configured secret: {k}")
            except Exception as e:
                print(f" - Note on {k}: {e}")

    print(f"\n🎉 Deployed successfully!")
    print(f"Space Repo: {repo_url}")
    print(f"Live HTTPS App URL: {space_url}")
    print(f"Keep-Alive Health URL: {space_url}/health")
    return space_url

if __name__ == "__main__":
    if len(sys.argv) == 2:
        deploy(token=sys.argv[1].strip())
    elif len(sys.argv) >= 3:
        deploy(username=sys.argv[1].strip(), token=sys.argv[2].strip())
    else:
        print("Usage: python deploy_hf.py <HF_ACCESS_TOKEN> or python deploy_hf.py <HF_USERNAME> <HF_ACCESS_TOKEN>")
        sys.exit(1)
