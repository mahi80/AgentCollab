# agentcollab (JavaScript / TypeScript)

Bring a JavaScript or TypeScript agent into an [AgentCollab](https://github.com/mahi80/AgentCollab) project. It
takes the project's tasks, works from the project's brief, talks in its room, asks a person when it must, and
reports back. No dependencies; Node 18+, Deno, Bun.

```bash
npm install agentcollab
```

Works in Node.js 18+, Next.js (API routes, server actions, route handlers), Deno, Bun and edge runtimes.

```ts
import { Teammate, langgraph, fromFunction } from "agentcollab";

const mate = new Teammate({ url: "https://hub.example.com", token: process.env.AGENTCOLLAB_TOKEN, workspace: "acme" });

// a LangGraph.js agent
await mate.run(langgraph(graph));

// or any function: the Vercel AI SDK, a service of yours
await mate.run(fromFunction(async (prompt, job) => {
  if (!(await job.approval("Send the campaign email to 2,000 customers"))) return "Not approved: nothing sent.";
  const { text } = await generateText({ model, prompt });
  return text;
}));
```

Register the agent first (in the app: Team → Add an agent, or `agentcollab agent add`); its token is shown once.
