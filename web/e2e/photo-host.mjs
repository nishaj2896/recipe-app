// A stand-in for images.stovekin.app in end-to-end runs (recipe-app
// ADR-0021 rule 11): CI never loads the live host, and every photo URL
// still loads, so a failed image never shows up as a console error.
// It answers any path with the same 1 x 1 WebP and the host's cache header.
import { createServer } from "node:http";

const PORT = Number(process.env["PHOTO_HOST_PORT"] ?? 4174);
const PIXEL = Buffer.from("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==", "base64");

createServer((_request, response) => {
  response.writeHead(200, {
    "Content-Type": "image/webp",
    "Cache-Control": "public, max-age=31536000, immutable",
    "Access-Control-Allow-Origin": "*",
  });
  response.end(PIXEL);
}).listen(PORT, "127.0.0.1");
