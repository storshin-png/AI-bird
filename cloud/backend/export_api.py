"""Download the same scoped tracking data available through the map API."""

import csv
import io
import json
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime

from auth_service import ClientScope, Permission, require_permission, require_scope

from .tracking_api import corridors_geojson, tracks_geojson

router = APIRouter(prefix="/api/v1/export", tags=["export"])
can_export = require_permission(Permission.EXPORT_READ, Permission.TRACKS_READ)
client_scope = require_scope("client")


def export_features(collection, file_format, name):
    collection = jsonable_encoder(collection)
    if file_format == "geojson":
        return Response(json.dumps(collection, ensure_ascii=False), media_type="application/geo+json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.geojson"'})

    fields = ["id", "level", "device_id", "ts", "bearing", "bearing_change",
              "species_id", "cluster_id", "track_count", "geometry"]
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for feature in collection["features"]:
        properties = feature["properties"].copy()
        # Text fields may originate in untrusted sensor metadata and must remain text in spreadsheets.
        for key, value in properties.items():
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
                properties[key] = "'" + value
        writer.writerow({**properties, "id": feature.get("id"),
                         "geometry": json.dumps(feature["geometry"], separators=(",", ":"))})
    return Response(stream.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


@router.get("/tracks", dependencies=[Depends(can_export)])
async def export_tracks(request: Request, format: Literal["csv", "geojson"] = "geojson",
                        device_id: str | None = None, limit: int = Query(100, ge=1, le=500),
                        scope: ClientScope = Depends(client_scope)):
    collection = await tracks_geojson(request, device_id=device_id, limit=limit, scope=scope)
    return export_features(collection, format, "tracks")


@router.get("/corridors", dependencies=[Depends(can_export)])
async def export_corridors(request: Request, species_id: UUID,
                           start: AwareDatetime = Query(alias="from"),
                           end: AwareDatetime = Query(alias="to"),
                           format: Literal["csv", "geojson"] = "geojson",
                           scope: ClientScope = Depends(client_scope)):
    collection = await corridors_geojson(request, species_id, start, end, scope)
    return export_features(collection, format, "corridors")
