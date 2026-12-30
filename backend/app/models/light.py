from pydantic import BaseModel, Field

from app.services.wiz_lights import MAX_BRIGHTNESS, MIN_BRIGHTNESS


class LightBulb(BaseModel):
    name: str
    reachable: bool
    on: bool
    brightness: int | None = None


class LightRoom(BaseModel):
    room: str
    # Bulbs configured in the room, how many answered the last poll, and how
    # many of those are on.
    lights: int
    reachable: int
    on: int
    # Average dimming %, of the bulbs that are on (or of all reachable ones
    # while the room is off).
    brightness: int | None = None
    bulbs: list[LightBulb]


class LightUpdate(BaseModel):
    on: bool | None = None
    # Setting a brightness also turns the room on.
    brightness: int | None = Field(default=None, ge=MIN_BRIGHTNESS, le=MAX_BRIGHTNESS)
