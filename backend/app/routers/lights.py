from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import require_auth
from app.models.light import LightRoom, LightUpdate
from app.services.wiz_lights import WizError, get_lights, set_room

router = APIRouter(prefix="/lights", tags=["lights"])


@router.get("", response_model=list[LightRoom])
async def list_lights():
    return get_lights()


@router.put("/{room}", status_code=204)
async def put_room(room: str, body: LightUpdate, _=Depends(require_auth)):
    try:
        await set_room(room, on=body.on, brightness=body.brightness)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No lights in {room}")
    except WizError as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.put("/{room}/bulbs/{bulb}", status_code=204)
async def put_bulb(room: str, bulb: str, body: LightUpdate, _=Depends(require_auth)):
    try:
        await set_room(room, on=body.on, brightness=body.brightness, bulb=bulb)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"No light {bulb} in {room}")
    except WizError as e:
        raise HTTPException(status_code=502, detail=str(e))
