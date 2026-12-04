"""JSON route API and the Leaflet map page."""

from __future__ import annotations

import json
import logging

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt

from fuel.services.planner import TripError, plan_trip

logger = logging.getLogger(__name__)


def home(request):
    return redirect("map")


@csrf_exempt
def route_api(request):
    if request.method != "POST":
        return JsonResponse({"error": "POST JSON to /api/route/."}, status=405)
    try:
        payload = json.loads(request.body.decode("utf-8") or "null")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Request body must be JSON."}, status=400)
    return _respond(payload)


def map_page(request):
    start = request.GET.get("start", "")
    finish = request.GET.get("finish", "")
    context = {
        "start": start,
        "finish": finish,
        "result": None,
        "error": None,
    }
    if not start and not finish:
        return render(request, "fuel/map.html", context)
    if not start or not finish:
        context["error"] = "Enter both a start and a finish."
        return render(request, "fuel/map.html", context)
    payload = {"start": start, "finish": finish}
    for key in ("range_miles", "mpg", "corridor_miles"):
        if request.GET.get(key):
            payload[key] = request.GET.get(key)
    status, body = _plan(payload)
    if status >= 400 and "geometry" not in body:
        context["error"] = body.get("message") or body.get("error") or "Could not plan that route."
        return render(request, "fuel/map.html", context)
    context["result"] = body
    if status >= 400:
        context["error"] = body.get("message") or body.get("error")
    return render(request, "fuel/map.html", context)


def _respond(payload: dict) -> JsonResponse:
    status, body = _plan(payload)
    response = JsonResponse(body, status=status)
    total = (body.get("timings_ms") or {}).get("total")
    if total is not None:
        response["X-Route-Time-Ms"] = str(total)
    return response


def _plan(payload: dict) -> tuple[int, dict]:
    try:
        status, body = plan_trip(payload)
    except TripError as exc:
        body = {"error": exc.args[0], **exc.payload}
        return exc.status, body
    except Exception:
        logger.exception("route planning failed")
        return 500, {"error": "internal error"}
    if status == 200:
        logger.info(
            "route %.1f mi stops=%s cost=%s osrm_calls=%s total_ms=%s",
            body.get("distance_miles") or 0,
            len(body.get("stops") or []),
            body.get("total_cost"),
            (body.get("external_calls") or {}).get("osrm"),
            (body.get("timings_ms") or {}).get("total"),
        )
    return status, body
