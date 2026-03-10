import express from "express";
import http from "http";
import { Server } from "socket.io";
import { routeMCPRequest } from "./routing/mcpRouter.js";

const app = express();
const server = http.createServer(app);
const io = new Server(server);

app.get("/", (req, res) => {
  res.send("V.A.L MCP Server Running");
});

io.on("connection", (socket) => {
  socket.on("mcp:request", async (req) => {
    const result = await routeMCPRequest(req);
    socket.emit(`mcp:response:${req.id}`, result);
  });
});

server.listen(3001);
