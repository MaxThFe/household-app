from datetime import datetime

from pydantic import BaseModel, model_validator


class VacationCreate(BaseModel):
    # Local time, 'YYYY-MM-DDTHH:MM'.
    start_at: str
    end_at: str

    @model_validator(mode="after")
    def check_range(self):
        start, end = datetime.fromisoformat(self.start_at), datetime.fromisoformat(self.end_at)
        if end <= start:
            raise ValueError("the return must be after the departure")
        self.start_at = start.strftime("%Y-%m-%dT%H:%M")
        self.end_at = end.strftime("%Y-%m-%dT%H:%M")
        return self


class VacationResponse(BaseModel):
    id: int
    start_at: str
    end_at: str
