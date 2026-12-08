import assert from "node:assert/strict";
import { once } from "node:events";
import { IncomingMessage, ServerResponse } from "node:http";
import { Duplex } from "node:stream";
import next from "next";

// Exercise the production HTTP handler without binding a port or depending on a browser.
const app = next({ dev: false, dir: process.cwd() });
await app.prepare();
try {
  const handle = app.getRequestHandler();

  async function get(path) {
    const chunks = [];
    const socket = new Duplex({
      writableHighWaterMark: 8 * 1024 * 1024,
      read() {},
      write(chunk, _encoding, callback) {
        chunks.push(chunk);
        callback();
      },
    });
    const request = new IncomingMessage(socket);
    request.method = "GET";
    request.url = path;
    request.headers.host = "localhost";
    const response = new ServerResponse(request);
    response.assignSocket(socket);
    await Promise.all([once(response, "finish"), handle(request, response)]);
    return { status: response.statusCode, body: Buffer.concat(chunks) };
  }

  const home = await get("/");
  assert.equal(home.status, 200);
  assert.match(home.body.toString(), /FAIRINO FR5 Control Studio/);
  assert.doesNotMatch(home.body.toString(), /Kinova|Gen3 Lite/i);
  assert.match(home.body.toString(), /Joint Control/);
  console.log("PASS GET /: studio and joint-control markup");
  assert.match(home.body.toString(), /Workcell Motion/);
  assert.match(home.body.toString(), /Plan TCP target/);
  assert.match(home.body.toString(), /Export plan/);
  console.log("PASS GET /: workcell and trajectory controls");
  assert.match(home.body.toString(), /MuJoCo Physics mode/);
  console.log("PASS GET /: physics entry");

  const urdf = await get("/robots/fr5-v6/robot.urdf");
  assert.equal(urdf.status, 200);
  assert.match(urdf.body.toString(), /name="j6"/);
  console.log("PASS GET /robots/fr5-v6/robot.urdf: pinned FAIRINO FR5 URDF");

  const visual = await get("/robots/fr5-v6/meshes/visual/base_link.DAE");
  assert.equal(visual.status, 200);
  assert.match(visual.body.toString(), /<COLLADA/);
  console.log("PASS FR5 Collada visual served");

  const missing = await get("/robots/fr5-v6/nonexistent.stl");
  assert.equal(missing.status, 404);
  console.log("PASS missing mesh URL: HTTP 404");
} finally {
  await app.close();
}
