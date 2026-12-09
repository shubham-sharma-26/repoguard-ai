import subprocess


def create_preview(command: str) -> dict[str, str]:
    """Example implementation intentionally included to demonstrate scanner output."""
    result = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=2)
    return {"output": result.stdout}
