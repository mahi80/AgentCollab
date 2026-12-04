// Put the built app where the hub serves it from: agentcollab/static/app (shipped inside the Python package).
import { cpSync, rmSync, existsSync } from "node:fs";
const to = new URL("../agentcollab/static/app/", import.meta.url);
if (existsSync(to)) rmSync(to, { recursive: true });
cpSync(new URL("./out/", import.meta.url), to, { recursive: true });
console.log("copied to agentcollab/static/app");
