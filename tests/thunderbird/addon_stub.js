"use strict";

const path = require("path");

const jobs = JSON.parse(process.argv[3]);
const seen = { answers: [], aborted: [], queries: [], opened: [] };
const reply = (status, body) => ({ status, json: async () => body });
const mailbox = JSON.parse(process.argv[4]).flatMap(({ copies = 1, ...m }) =>
  Array(copies).fill({
    id: 7,
    folder: { path: "/Sent" },
    date: new Date(0),
    subject: "",
    author: "",
    recipients: [],
    ccList: [],
    bccList: [],
    attachments: [],
    ...m,
  })
);
const address = (text) => text.match(/[^\s<]*@[^\s>]*|$/)[0].toLowerCase();
const from = (wanted, people) =>
  people.some((person) => address(person) === address(wanted));
const matches = (query, m) =>
  (!query.subject || m.subject.includes(query.subject)) &&
  (!query.author || from(query.author, [m.author])) &&
  (!query.recipients ||
    from(query.recipients, [...m.recipients, ...m.ccList, ...m.bccList]));
let release = null;
let pages = [];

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
      seen.queries.push(query);
      const list = query.attachment ? "stuck" : "whole";
      const found = mailbox.filter((m) => matches(query, m));
      pages = [];
      while (found.length || !pages.length) {
        pages.push(found.splice(0, 100));
      }
      return query.returnMessageListId
        ? list
        : browser.messages.continueList(list);
    },
    continueList: (list) =>
      list === "whole"
        ? Promise.resolve({
            messages: pages.shift(),
            id: pages.length ? list : null,
          })
        : new Promise((resolve) => {
            release = resolve;
          }),
    abortList: async (list) => {
      seen.aborted.push(list);
      if (release) {
        release({ id: null, messages: [] });
      }
    },
    listAttachments: async (id) => {
      seen.opened.push(id);
      return mailbox.find((m) => m.id === id).attachments;
    },
    update: async () => {},
  },
};

setTimeout(() => {
  console.error("The add-on stopped taking jobs.");
  process.exit(1);
}, 10000);

require(path.resolve(process.argv[2]));
