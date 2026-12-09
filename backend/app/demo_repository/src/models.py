from pydantic import BaseModel


class PreviewRequest(BaseModel):
    command: str
