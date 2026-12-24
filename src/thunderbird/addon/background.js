"use strict";

const CAP = 20000;
const LONGEST = 1800;
const NOT_READY = "2153054241";
const ADDRESS = /[^\s<,;@]@[^\s>,;@]+\.[^\s>,;@]/;
const TEXT = {
  subject: (h) => h.subject,
  author: (h) => h.author,
  recipients: (h) => [...h.recipients, ...h.ccList, ...h.bccList].join("\n"),
};
const settings = fetch(browser.runtime.getURL("config.json")).then((r) =>
  r.json()
);
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

async function account() {
  const address = (await settings).address.toLowerCase();
  for (const a of await browser.accounts.list(false)) {
    if (a.identities.some((i) => i.email.toLowerCase() === address)) {
      return a;
    }
  }
  throw new Error(`Thunderbird has no account for ${address}`);
}

function flatten(list, out = []) {
  for (const folder of list) {
    out.push(folder);
    flatten(folder.subFolders || [], out);
  }
  return out;
}

async function folders(a) {
  const root = a.rootFolder ? a.rootFolder.id : a;
  return flatten(await browser.folders.getSubFolders(root, true));
}

async function folder(a, path) {
  const found = (await folders(a)).find((f) => f.path === path);
  if (!found) {
    throw new Error(`No folder ${path}. Use list_folders for the paths.`);
  }
  return found;
}

function summary(h) {
  return {
    id: `${h.headerMessageId} ${h.folder.path}`,
    folder: h.folder.path,
    subject: h.subject,
    sender: h.author,
    to: h.recipients.join(", "),
    cc: h.ccList.join(", "),
    date: h.date.getTime(),
    read: h.read,
    flagged: h.flagged,
    size: h.size,
  };
}

async function find(id) {
  const cut = id.indexOf(" /");
  const a = await account();
  const where = await folder(a, id.slice(cut + 1));
  const page = await browser.messages.query({
    folderId: where.id,
    headerMessageId: id.slice(0, cut),
  });
  if (page.id) {
    await browser.messages.abortList(page.id);
  }
  if (!page.messages.length) {
    throw new Error("No such message. It may have moved: search again.");
  }
  return page.messages[0];
}

function texts(part, plain, html) {
  if (part.body && !part.name) {
    if (part.contentType === "text/plain") {
      plain.push(part.body);
    } else if (part.contentType === "text/html") {
      html.push(part.body);
    }
  }
  for (const child of part.parts || []) {
    texts(child, plain, html);
  }
}

async function described(f) {
  const info = await browser.folders.getFolderInfo(f.id);
  return {
    path: f.path,
    name: f.name,
    roles: f.specialUse || [],
    total: info.totalMessageCount || 0,
    unread: info.unreadMessageCount || 0,
  };
}

async function headers(ids) {
  const out = [];
  for (const id of ids) {
    out.push(await find(id));
  }
  return out;
}

async function firstIn(query) {
  const page = await browser.messages.query(query);
  if (page.id) {
    await browser.messages.abortList(page.id);
  }
  return page.messages[0];
}

async function silenceLaterErrors(where) {
  const h = await firstIn({ folderId: where.id });
  if (h) {
    await browser.messages.update(h.id, { flagged: h.flagged });
  }
}

async function opened(where, work) {
  const [tab] = await browser.mailTabs.query({});
  const before = tab && tab.displayedFolder;
  if (tab) {
    await browser.mailTabs.update(tab.id, { displayedFolder: where });
  }
  try {
    return await work();
  } finally {
    if (before) {
      await browser.mailTabs.update(tab.id, { displayedFolder: before });
      await silenceLaterErrors(before).catch(() => {});
    }
    await silenceLaterErrors(where).catch(() => {});
  }
}

async function until(seconds, done) {
  for (let waited = 0; waited < seconds; waited += 2) {
    if (await done()) {
      return true;
    }
    await sleep(2000);
  }
  return false;
}

function accepted(change) {
  const late = sleep(20000).then(() => {
    throw new Error(
      "The change did not go through. The mail server probably refused " +
        "it. Check list_folders before trying again: after a refused " +
        "rename it can show both the old and the new name."
    );
  });
  return Promise.race([change, late]);
}

async function holds(where, h) {
  const query = { folderId: where.id, headerMessageId: h.headerMessageId };
  return Boolean(await firstIn(query));
}

async function moveSome(some, where) {
  for (let tries = 0; ; tries += 1) {
    try {
      return await browser.messages.move(
        some.map((h) => h.id),
        where.id
      );
    } catch (e) {
      if (!String(e.message || e).includes(NOT_READY)) {
        throw e;
      }
      if (tries >= 8) {
        throw new Error(
          "The mail provider has not finished creating that folder. " +
            "Try again in a minute."
        );
      }
      await sleep(15000);
    }
  }
}

async function synced(where, done) {
  for (let tries = 0; tries < 6; tries += 1) {
    if (await opened(where, () => until(20, done))) {
      return true;
    }
    await sleep(10000);
  }
  return false;
}

async function carry(found, where) {
  await each(found, 200, (some) => moveSome(some, where));
  const last = found[found.length - 1];
  return synced(where, () => holds(where, last));
}

async function moveTo(ids, where) {
  const found = await headers(ids);
  const settled = await carry(found, where);
  return {
    folder: where.path,
    ids: found.map((h) => `${h.headerMessageId} ${where.path}`),
    settled,
  };
}

async function mark(found, change) {
  for (const [i, key] of Object.keys(change).entries()) {
    if (i) {
      await sleep(found.length * 800 + 4000);
    }
    await each(found, 1, ([h]) =>
      browser.messages.update(h.id, { [key]: change[key] })
    );
  }
}

function fits(h, wanted) {
  return Object.entries(wanted).every(([key, part]) =>
    TEXT[key](h).toLowerCase().includes(part)
  );
}

async function attached(h) {
  return (await browser.messages.listAttachments(h.id)).length > 0;
}

async function matching(args) {
  const a = await account();
  const query = { accountId: a.id, returnMessageListId: true };
  const wanted = {};
  if (args.folder) {
    query.folderId = (await folder(a, args.folder)).id;
  }
  if (args.body) {
    query.body = args.body;
  }
  if (args.subject) {
    wanted.subject = args.subject.toLowerCase();
  }
  for (const key of ["author", "recipients"]) {
    if (ADDRESS.test(args[key])) {
      query[key] = args[key];
    } else if (args[key]) {
      wanted[key] = args[key].toLowerCase();
    }
  }
  for (const key of ["unread", "flagged", "attachment"]) {
    if (typeof args[key] === "boolean") {
      query[key] = args[key];
    }
  }
  if (args.since) {
    query.fromDate = new Date(args.since);
  }
  if (args.before) {
    query.toDate = new Date(args.before);
  }
  const late = "attachment" in query && Object.keys(wanted).length > 0;
  if (late) {
    delete query.attachment;
  }
  const list = await browser.messages.query(query);
  const stop = () => browser.messages.abortList(list).catch(() => {});
  args.signal.addEventListener("abort", stop);
  let page = { id: list };
  const all = [];
  try {
    while (page.id && all.length <= CAP) {
      page = await browser.messages.continueList(page.id);
      for (const h of page.messages.filter((m) => fits(m, wanted))) {
        args.signal.throwIfAborted();
        if (!late || (await attached(h)) === args.attachment) {
          all.push(h);
        }
      }
    }
  } finally {
    args.signal.removeEventListener("abort", stop);
  }
  if (args.signal.aborted) {
    throw new Error("The search ran out of time.");
  }
  if (page.id) {
    await browser.messages.abortList(page.id);
  }
  all.sort((x, y) => y.date - x.date);
  return { all, capped: all.length > CAP };
}

async function expected(args) {
  const { all, capped } = await matching(args);
  if (capped || all.length !== args.expected) {
    const found = capped ? `more than ${CAP}` : all.length;
    throw new Error(
      `${found} messages match, not ${args.expected}. Nothing was changed.`
    );
  }
  return all;
}

async function each(all, size, change) {
  for (let done = 0; done < all.length; done += size) {
    try {
      await change(all.slice(done, done + size));
    } catch (e) {
      throw new Error(
        `Changed ${done} of ${all.length}, then failed: ${e.message || e}`
      );
    }
  }
}

function marks(args) {
  const change = {};
  for (const key of ["read", "flagged"]) {
    if (typeof args[key] === "boolean") {
      change[key] = args[key];
    }
  }
  return change;
}

const commands = {
  async profile() {
    const a = await account();
    return {
      address: (await settings).address,
      folders: (await folders(a)).length,
    };
  },

  async folders() {
    const out = [];
    for (const f of await folders(await account())) {
      out.push(await described(f));
    }
    return out;
  },

  async move(args) {
    return moveTo(args.ids, await folder(await account(), args.folder));
  },

  async trash(args) {
    const all = await folders(await account());
    const where = all.find((f) => (f.specialUse || []).includes("trash"));
    if (!where) {
      throw new Error("This mailbox has no Trash folder.");
    }
    return moveTo(args.ids, where);
  },

  async mark(args) {
    await mark(await headers(args.ids), marks(args));
    return (await headers(args.ids)).map(summary);
  },

  async create_folder(args) {
    const a = await account();
    const top = a.rootFolder ? a.rootFolder.id : a;
    const parent = args.parent ? (await folder(a, args.parent)).id : top;
    const made = await accepted(browser.folders.create(parent, args.name));
    return described(made);
  },

  async rename_folder(args) {
    const old = await folder(await account(), args.folder);
    if ((old.specialUse || []).length) {
      throw new Error(`${old.path} is a built-in folder and keeps its name.`);
    }
    const before = (await browser.folders.getFolderInfo(old.id))
      .totalMessageCount;
    const made = await accepted(browser.folders.rename(old.id, args.name));
    await sleep(90000);
    if (before) {
      await synced(made, async () => {
        const now = await browser.folders.getFolderInfo(made.id);
        return now.totalMessageCount === before;
      });
    }
    return described(made);
  },

  async search(args) {
    const { all, capped } = await matching(args);
    return {
      total: all.length,
      capped,
      messages: all
        .slice(args.offset, args.offset + args.max_results)
        .map(summary),
    };
  },

  async move_matching(args) {
    const where = await folder(await account(), args.to);
    const all = await expected(args);
    const settled = await carry(all, where);
    return { count: all.length, folder: where.path, settled };
  },

  async mark_matching(args) {
    const change = marks({ read: args.set_read, flagged: args.set_flagged });
    const all = await expected(args);
    await mark(all, change);
    return { count: all.length };
  },

  async message(args) {
    const h = await find(args.id);
    const out = summary(h);
    out.attachments = (await browser.messages.listAttachments(h.id)).map(
      (p) => ({
        part: p.partName,
        filename: p.name,
        mime_type: p.contentType,
        size: p.size,
      })
    );
    if (args.format === "raw") {
      out.raw = await browser.messages.getRaw(h.id, {
        data_format: "BinaryString",
      });
    } else if (args.format !== "metadata") {
      const plain = [];
      const html = [];
      texts(await browser.messages.getFull(h.id), plain, html);
      out.plain = plain.join("\n");
      out.html = html.join("\n");
    }
    return out;
  },

  async attachment(args) {
    const h = await find(args.id);
    const file = await browser.messages.getAttachmentFile(h.id, args.part);
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return { data: btoa(binary) };
  },
};

async function post(path, body) {
  const { port, token } = await settings;
  return fetch(`http://127.0.0.1:${port}${path}`, {
    method: "POST",
    body: JSON.stringify({ token, ...body }),
  });
}

function timed(job) {
  const seconds = job.wait || LONGEST;
  const signal = AbortSignal.timeout(seconds * 1000);
  const late = new Promise((_, fail) => {
    signal.addEventListener("abort", () =>
      fail(
        new Error(
          `${job.command} did not finish in ${seconds} seconds. If it was ` +
            "a change it may still be running: search again before " +
            "repeating it."
        )
      )
    );
  });
  return Promise.race([commands[job.command]({ ...job.args, signal }), late]);
}

async function serve() {
  for (;;) {
    try {
      const reply = await post("/next", {});
      if (reply.status !== 200) {
        if (reply.status !== 204) {
          await sleep(3000);
        }
        continue;
      }
      const job = await reply.json();
      let answer;
      try {
        if (!Object.hasOwn(commands, job.command)) {
          throw new Error(`unknown command ${job.command}`);
        }
        answer = { result: await timed(job) };
      } catch (e) {
        answer = { error: String(e.message || e) };
      }
      await post("/done", { id: job.id, ...answer });
    } catch (e) {
      await sleep(3000);
    }
  }
}

serve();
