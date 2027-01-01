"""Add read-only synthetic text pages only inside the networkless test origin."""

import json
from pathlib import Path

from starlette.responses import Response
from starlette.routing import Route

from dmz import fixture

pages = json.loads(Path("/pages.json").read_text())


async def page(request):
    name = request.path_params["name"]
    host, text = pages.get(name, ("", ""))
    if not host or request.url.hostname != f"{host}.fixture.test":
        return Response(status_code=404)
    return Response(text, media_type="text/plain")


fixture.app.router.routes.insert(0, Route("/dr09/{name}", page))
fixture.serve()
