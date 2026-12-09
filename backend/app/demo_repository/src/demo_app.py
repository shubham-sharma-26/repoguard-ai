from fastapi import FastAPI
from src.models import PreviewRequest
from src.service import create_preview

app = FastAPI()


@app.post("/previews")
async def submit_preview(request: PreviewRequest) -> dict[str, str]:
    """Accept a preview request and delegate its processing."""
    return create_preview(request.command)
