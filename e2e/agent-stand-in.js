// A stand-in for the agent's service, so the end-to-end tests never reach the one
// `npm run dev` starts. It answers every request and keeps each post's path and
// body.
import { createServer } from "node:http";

const PORT = 8003;
const received = [];

createServer((request, response) => {
  let body = "";
  request.on("data", (chunk) => {
    body += chunk;
  });
  request.on("end", () => {
    if (request.method === "POST")
      received.push({
        path: request.url,
        body: body ? JSON.parse(body) : null,
      });
    const answer =
      request.url === "/received" ? received : { status: "starting" };
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end(JSON.stringify(answer));
  });
}).listen(PORT, "127.0.0.1");
