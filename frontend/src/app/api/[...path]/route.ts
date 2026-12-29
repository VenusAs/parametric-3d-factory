import { request as httpRequest } from "node:http";
import { Readable } from "node:stream";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

async function route(request: Request) {
  const path = new URL(request.url).pathname;
  if (!/^\/api\/[a-z0-9/-]+$/.test(path)) return new Response(null, { status: 404 });
  const headers: Record<string, string> = {};
  const connection = path === "/api/connection" || path === "/api/connection/";
  const maxBytes = connection ? 2048 : path === "/api/plan" ? 3_300_000 : 150000;
  if (connection && request.method === "POST") {
    const origin = request.headers.get("origin");
    const host = request.headers.get("host");
    const local = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/i.test(host ?? "");
    if (
      !host ||
      (origin !== "https://" + host && !(local && origin === "http://" + host)) ||
      request.headers.get("sec-fetch-site") !== "same-origin" ||
      request.headers.get("x-factory-action") !== "connection"
    ) {
      return Response.json({ detail: "请在本机工作台或同源 HTTPS 页面中设置密钥。" }, { status: 403 });
    }
    headers["x-factory-action"] = "connection";
  }
  for (const name of ["cookie", "content-type", "sec-fetch-site", "accept"]) {
    const value = request.headers.get(name);
    if (value) headers[name] = value;
  }
  const length = Number(request.headers.get("content-length") ?? 0);
  if (length > maxBytes || !Number.isFinite(length)) return new Response(null, { status: 413 });
  const chunks: Uint8Array[] = [];
  if (request.body && request.method === "POST") {
    let received = 0;
    const reader = request.body.getReader();
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      received += value.length;
      if (received > maxBytes) {
        await reader.cancel();
        return new Response(null, { status: 413 });
      }
      chunks.push(value);
    }
  }
  const buffer = Buffer.concat(chunks);
  if (request.method === "POST") headers["content-length"] = String(buffer.length);
  const socket = process.env.FACTORY_API_SOCKET;
  const host = socket
    ? { socketPath: socket }
    : { hostname: "127.0.0.1", port: Number(process.env.FACTORY_API_PORT ?? 8100) };
  // Stream the upstream response directly. This keeps SSE heartbeats and binary
  // downloads intact, and aborting fetch propagates through to FastAPI.
  return new Promise<Response>((resolve) => {
    const upstream = httpRequest(
      {
        ...host,
        path,
        headers,
        method: request.method,
        signal: request.signal,
        agent: false,
      },
      (res) => {
        const out = new Headers({ "cache-control": "private, no-store, no-transform" });
        for (const name of [
          "content-type",
          "set-cookie",
          "content-disposition",
          "x-accel-buffering",
          "retry-after",
          "content-length",
        ]) {
          const value = res.headers[name];
          if (typeof value === "string") out.set(name, value);
          if (Array.isArray(value)) value.forEach((v) => out.append(name, v));
        }
        resolve(
          new Response(Readable.toWeb(res) as ReadableStream<Uint8Array>, {
            status: res.statusCode,
            headers: out,
          }),
        );
      },
    );
    upstream.on("error", () =>
      resolve(Response.json({ detail: "几何服务暂时不可用，请检查 API 状态。" }, { status: 502 })),
    );
    upstream.end(buffer);
  });
}

export { route as GET, route as POST, route as DELETE };
