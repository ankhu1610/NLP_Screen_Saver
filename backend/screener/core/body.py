from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RequestSizeLimit:
    """Bound request buffering even for chunked bodies on the standalone API."""

    def __init__(self, app: ASGIApp, maximum: int = 65536):
        self.app = app
        self.maximum = maximum

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        length = headers.get(b"content-length")
        error = None
        if length is not None:
            if not length.isdigit() or len(length) > 20:
                error = (400, "Invalid content length.")
            elif int(length) > self.maximum:
                error = (413, "Request is too large.")
        if error is None and scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(chunk) > self.maximum - len(body):
                    error = (413, "Request is too large.")
                    break
                body.extend(chunk)
                if not message.get("more_body"):
                    break
            if error is None:
                pending = True

                async def replay() -> Message:
                    nonlocal pending
                    if pending:
                        pending = False
                        return {"type": "http.request", "body": bytes(body), "more_body": False}
                    return await receive()

                await self.app(scope, replay, send)
                return
        if error:
            status, title = error
            await JSONResponse(
                {
                    "type": "/errors/" + str(status),
                    "title": title,
                    "status": status,
                    "errors": [],
                    "request_id": scope.get("state", {}).get("request_id"),
                },
                status_code=status,
                media_type="application/problem+json",
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)
