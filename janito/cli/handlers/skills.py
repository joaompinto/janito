"""
Handler functions for skill management.

Skills are extensions that provide additional tools and capabilities to the CLI.
They are typically installed from GitHub repositories in a specific format.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ...tooling.skills_provider import get_default_skills_dir


def _ensure_skills_dir() -> Path:
    """Ensure the skills directory exists."""
    skills_dir = get_default_skills_dir()
    skills_dir.mkdir(parents=True, exist_ok=True)
    return skills_dir


def _get_installed_skills() -> list[dict[str, Any]]:
    """Scan the skills directory to find installed skills.

    Returns:
        List of skill entries with name and path
    """
    skills_dir = _ensure_skills_dir()
    skills = []
    for item in skills_dir.iterdir():
        if item.is_dir() and not item.name.startswith("."):
            skills.append(
                {
                    "name": item.name,
                    "path": str(item),
                }
            )
    return sorted(skills, key=lambda s: s["name"])


def _parse_github_url(url: str) -> tuple[str, str, str, str]:
    """Parse a GitHub URL to extract owner, repo, branch, and skill path.

    Args:
        url: GitHub URL (e.g., https://github.com/user/awesome-copilot/tree/main/skills/git-commit)

    Returns:
        Tuple of (owner, repo, branch, skill_path)

    Raises:
        ValueError: If the URL is not a valid GitHub URL
    """
    # Pattern: https://github.com/{owner}/{repo}/tree/{branch}/{path}
    pattern = r"(?:https?://)?github\.com/([^/]+)/([^/]+)/tree/([^/]+)/(.+)"
    match = re.match(pattern, url)

    if not match:
        raise ValueError(f"Invalid GitHub URL format: {url}")

    owner, repo, branch, skill_path = match.groups()
    return owner, repo, branch, skill_path


def _copy_dir(src: Path, dst: Path) -> None:
    """Copy a directory recursively to a destination.

    Args:
        src: Source directory
        dst: Destination directory
    """
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def _clone_repository(repo_url: str, branch: str, temp_dir: str) -> bool:
    """Clone ``repo_url`` into ``temp_dir``; returns False on failure."""
    print("Cloning repository to temporary directory...")
    clone_cmd = [
        "git",
        "clone",
        "--depth",
        "1",
        "--branch",
        branch,
        repo_url,
        temp_dir,
    ]
    result = subprocess.run(clone_cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("Error cloning repository:")
        print(result.stderr)
        return False

    print("Clone successful.")
    print()
    return True


def _install_skill_dir(skill_src: Path, skill_path: str, skill_name: str) -> bool:
    """Validate and copy the skill directory; returns False on failure."""
    # Validate skill directory exists
    if not skill_src.exists():
        print(f"Error: Skill directory not found: {skill_path}")
        return False

    if not skill_src.is_dir():
        print(f"Error: Skill path is not a directory: {skill_path}")
        return False

    # Copy skill to ~/.config/janito/skills/
    skill_dst = get_default_skills_dir() / skill_name
    print(f"Copying skill to {skill_dst}...")
    _ensure_skills_dir()
    _copy_dir(skill_src, skill_dst)
    print("Copy successful.")
    print()
    return True


def _cleanup_temp_dir(temp_dir: str) -> None:
    """Remove a temporary clone dir, handling Windows read-only files."""
    if not os.path.exists(temp_dir):
        return
    try:
        shutil.rmtree(temp_dir)
    except PermissionError:
        # On Windows, git files may be read-only; try with chmod
        import stat

        for root, dirs, files in os.walk(temp_dir):
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), stat.S_IWUSR | stat.S_IRUSR)
                except OSError:
                    pass
            for f in files:
                try:
                    os.chmod(os.path.join(root, f), stat.S_IWUSR | stat.S_IRUSR)
                except OSError:
                    pass
        try:
            shutil.rmtree(temp_dir)
        except OSError:
            pass


def handle_install_skill(url: str) -> int:
    """Install a skill from a GitHub URL.

    The URL should point to a skill directory in a GitHub repository.
    Example: https://github.com/user/awesome-copilot/tree/main/skills/git-commit

    For GitHub URLs:
    1. Parse the URL to extract owner, repo, branch, and skill path
    2. Clone the repository to a temporary directory
    3. Copy the skill directory to ~/.config/janito/skills/<skill-name>
    4. Register the skill in ~/.config/janito/skills/skills.json
    5. Clean up the temporary directory

    Args:
        url: GitHub URL to the skill

    Returns:
        Exit code (0 for success, non-zero for error)
    """
    print(f"Installing skill from: {url}")
    print()

    # Parse the GitHub URL
    try:
        owner, repo, branch, skill_path = _parse_github_url(url)
    except ValueError as e:
        print(f"Error: {e}")
        return 1

    skill_name = os.path.basename(skill_path)
    repo_url = f"https://github.com/{owner}/{repo}.git"

    print(f"Repository: {owner}/{repo}")
    print(f"Branch: {branch}")
    print(f"Skill path: {skill_path}")
    print(f"Skill name: {skill_name}")
    print()

    # Create a temporary directory for cloning
    temp_dir = tempfile.mkdtemp(prefix="janito_skill_")

    try:
        if not _clone_repository(repo_url, branch, temp_dir):
            return 1

        # Source path and copy skill to ~/.config/janito/skills/
        skill_src = Path(temp_dir) / skill_path
        if not _install_skill_dir(skill_src, skill_path, skill_name):
            return 1
        print(f"[OK] Skill '{skill_name}' installed successfully!")

    except Exception as e:  # noqa: BLE001 - install must report any failure as exit 1
        print(f"Error installing skill: {e}")
        return 1

    finally:
        # Clean up temporary directory (ignore errors on Windows)
        _cleanup_temp_dir(temp_dir)

    return 0


def handle_list_skills(args) -> int:
    """List all installed skills.

    Args:
        args: Parsed command line arguments

    Returns:
        Exit code (0 for success)
    """
    skills = _get_installed_skills()

    if not skills:
        print("No skills installed.")
        print()
        print("Install a skill using:")
        print("  janito --install-skill https://github.com/user/repo/tree/main/skills/skill-name")
        return 0

    print(f"Installed skills ({len(skills)}):")
    print()

    for skill in skills:
        name = skill.get("name", "unknown")
        path = skill.get("path", "")

        print(f"  {name}")
        print(f"    Path: {path}")
        print()

    return 0


def handle_uninstall_skill(name: str) -> int:
    """Uninstall a skill by name.

    Args:
        name: Name of the skill to uninstall

    Returns:
        Exit code (0 for success, non-zero for error)
    """
    print(f"Uninstalling skill: {name}")
    print()

    # Scan for installed skills
    skills = _get_installed_skills()
    skill_names = [s["name"] for s in skills]

    if name not in skill_names:
        print(f"Error: Skill '{name}' not found.")
        print("Use --list-skills to see installed skills.")
        return 1

    # Remove skill directory
    skill_path = get_default_skills_dir() / name

    if skill_path.exists():
        print(f"Removing skill files from {skill_path}...")
        shutil.rmtree(skill_path)
        print("[OK] Skill files removed.")
    else:
        print(f"Warning: Skill directory not found at {skill_path}")

    print()
    print(f"[OK] Skill '{name}' uninstalled successfully!")

    return 0
