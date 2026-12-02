"""키트 요청 주체를 그대로 보여 주는 시험 주소(#1556) — 전체 주소 위에 `/kit-probe` 하나를 얹는다.

`override_settings(ROOT_URLCONF="tests.kit_probe_urls")` 로만 쓴다. 미들웨어 스택은 운영과 같다 — 주소만 하나 더하다.
"""

from __future__ import annotations

import dataclasses

from django.http import JsonResponse
from django.urls import path

from config.urls import urlpatterns as app_urlpatterns
from sandcorp_kit.core.tenancy import request_principal


def kit_probe(request):
    principal = request_principal(request)
    if principal is None:
        return JsonResponse({"principal": None})
    data = dataclasses.asdict(principal)
    data["scopes"] = sorted(data["scopes"])
    return JsonResponse({"principal": data})


urlpatterns = [path("kit-probe", kit_probe), *app_urlpatterns]
