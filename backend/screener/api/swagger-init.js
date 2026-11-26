SwaggerUIBundle({
  url: "/api/v1/openapi.json",
  dom_id: "#swagger-ui",
  validatorUrl: null,
  deepLinking: true,
  async requestInterceptor(request) {
    const url = new URL(request.url, window.location.href);
    const isWrite = ["POST", "PUT", "PATCH", "DELETE"].includes(
      (request.method || "GET").toUpperCase(),
    );
    const startsSession = [
      "/api/v1/auth/demo",
      "/api/v1/auth/register",
      "/api/v1/auth/login",
    ].includes(url.pathname);
    if (
      url.origin === window.location.origin &&
      url.pathname.startsWith("/api/v1/") &&
      isWrite &&
      !startsSession
    ) {
      const session = await fetch("/api/v1/auth/me", {
        credentials: "same-origin",
        cache: "no-store",
      });
      if (session.ok) {
        const account = await session.json();
        if (account.csrf_token)
          request.headers["X-CSRF-Token"] = account.csrf_token;
      }
    }
    return request;
  },
});
