// A stand-in for the agent's service, so the end-to-end tests never reach the one
// `npm run dev` starts. It answers every request and keeps the paths of the posts.
import { createServer } from "node:http";

const PORT = 8003;
const received = [];

createServer((request, response) => {
  if (request.method === "POST") received.push(request.url);
  const body = request.url === "/received" ? received : { status: "ok" };
  response.writeHead(200, { "Content-Type": "application/json" });
  response.end(JSON.stringify(body));
}).listen(PORT, "127.0.0.1");
