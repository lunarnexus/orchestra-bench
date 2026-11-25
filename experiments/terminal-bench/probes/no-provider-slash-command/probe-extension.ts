import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function probeExtension(pi: ExtensionAPI) {
  // Fail-closed guard: if any provider request is attempted, throw.
  pi.on("before_provider_request", (event, ctx) => {
    throw new Error(
      "PROBE GUARD TRIPPED: before_provider_request fired — model call attempted in no-provider probe"
    );
  });

  // Register /probe command that appends an observable marker entry.
  pi.registerCommand("probe", {
    description: "No-provider probe: append marker and exit",
    handler: async (args, ctx) => {
      pi.appendEntry("probe-marker", {
        ts: new Date().toISOString(),
        args,
        mode: ctx.mode,
      });
    },
  });
}
