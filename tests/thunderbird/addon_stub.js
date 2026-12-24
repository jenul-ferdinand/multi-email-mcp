"use strict";

const path = require("path");

const jobs = JSON.parse(process.argv[3]);
const seen = {
  answers: [],
  aborted: [],
  queries: [],
  opened: [],
  shown: [],
  refused: [],
};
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
const folders = {
  f: { path: "/Sent" },
  full: { path: "/Full", total: 3, holds: 3, lag: 60 },
  empty: { path: "/Empty", total: 0, holds: 0, lag: 60 },
  stuck: { path: "/Stuck", total: 3, holds: 3, lag: Infinity },
  locked: { path: "/Locked", total: 3, refuses: true },
  haunted: { path: "/Haunted", total: 3, refuses: true, ghost: true },
};
const loud = new Set();
const later = setTimeout;
let clock = 0;
let release = null;
let pages = [];

globalThis.setTimeout = (done, ms) => {
  clock += ms / 1000;
  return later(done);
};

globalThis.fetch = async (url, options) => {
  if (url === "config.json") {
    return reply(200, { address: "me@x.test", port: 1, token: "t" });
  }
  if (url.endsWith("/done")) {
    seen.answers.push(JSON.parse(options.body));
    return reply(200);
  }
  if (!jobs.length) {
    console.log(JSON.stringify({ ...seen, clock, loud: [...loud] }));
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
  folders: {
    getSubFolders: async () =>
      Object.entries(folders).map(([id, f]) => ({ id, path: f.path })),
    getFolderInfo: async (id) => ({ totalMessageCount: folders[id].total }),
    create: async (parent, name) => {
      const f = folders[parent];
      if (f.refuses) {
        return new Promise(() => {});
      }
      const path = `${f.path}/${name}`;
      folders.made = { path, total: 0 };
      return { id: "made", path, name };
    },
    rename: async (id, name) => {
      const f = folders[id];
      const path = `/${name}`;
      if (f.ghost) {
        folders.ghost = { path, total: 0 };
      }
      if (f.refuses) {
        return new Promise(() => {});
      }
      if (clock < f.ready) {
        seen.refused.push(clock);
      }
      delete folders[id];
      folders.renamed = { ...f, path, total: 0, ready: clock + f.lag };
      return { id: "renamed", path, name };
    },
  },
  mailTabs: {
    query: async () => [{ id: 1, displayedFolder: { id: "f" } }],
    update: async (tab, { displayedFolder: { id } }) => {
      const f = folders[id];
      loud.add(f.path);
      if (id !== "renamed") {
        return;
      }
      seen.shown.push(clock);
      if (clock < f.ready) {
        seen.refused.push(clock);
      } else {
        f.total = f.holds;
      }
    },
  },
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
    update: async () => {
      const { folderId } = seen.queries.at(-1);
      loud.delete(folders[folderId]?.path);
    },
  },
};

later(() => {
  console.error("The add-on stopped taking jobs.");
  process.exit(1);
}, 10000);

require(path.resolve(process.argv[2]));
