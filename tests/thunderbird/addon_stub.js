"use strict";

const path = require("path");

const jobs = JSON.parse(process.argv[3]);
const seen = { answers: [], aborted: [] };
const reply = (status, body) => ({ status, json: async () => body });
let release = null;

globalThis.fetch = async (url, options) => {
  if (url === "config.json") {
    return reply(200, { address: "me@x.test", port: 1, token: "t" });
  }
  if (url.endsWith("/done")) {
    seen.answers.push(JSON.parse(options.body));
    return reply(200);
  }
  if (!jobs.length) {
    console.log(JSON.stringify(seen));
    process.exit(0);
  }
  return reply(200, jobs.shift());
};

globalThis.browser = {
  runtime: { getURL: (name) => name },
  accounts: {
    list: async () => [
      {
        id: "a",
        rootFolder: { id: "root" },
        identities: [{ email: "me@x.test" }],
      },
    ],
  },
  folders: { getSubFolders: async () => [{ id: "f", path: "/Sent" }] },
  messages: {
    query: async (query) => {
      const list = query.attachment ? "stuck" : "whole";
      return query.returnMessageListId
        ? list
        : browser.messages.continueList(list);
    },
    continueList: (list) =>
      list === "whole"
        ? Promise.resolve({ id: null, messages: [{ id: 7 }] })
        : new Promise((resolve) => {
            release = resolve;
          }),
    abortList: async (list) => {
      seen.aborted.push(list);
      release({ id: null, messages: [] });
    },
    update: async () => {},
  },
};

setTimeout(() => {
  console.error("The add-on stopped taking jobs.");
  process.exit(1);
}, 10000);

require(path.resolve(process.argv[2]));
