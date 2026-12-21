"use strict";

const CAP = 20000;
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

async function moveTo(ids, where) {
  const found = await headers(ids);
  await browser.messages.move(
    found.map((h) => h.id),
    where.id
  );
  return {
    folder: where.path,
    ids: found.map((h) => `${h.headerMessageId} ${where.path}`),
  };
}

async function matching(args) {
  const a = await account();
  const query = { accountId: a.id };
  if (args.folder) {
    query.folderId = (await folder(a, args.folder)).id;
  }
  for (const key of ["author", "recipients", "subject", "body"]) {
    if (args[key]) {
      query[key] = args[key];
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
  // shortcut: past CAP matches the newest may be missing, as the API
  // promises no order; page by date range if that ever bites.
  let page = await browser.messages.query(query);
  let all = page.messages;
  while (page.id && all.length < CAP) {
    page = await browser.messages.continueList(page.id);
    all = all.concat(page.messages);
  }
  if (page.id) {
    await browser.messages.abortList(page.id);
  }
  all.sort((x, y) => y.date - x.date);
  return { all, capped: Boolean(page.id) };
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
    const change = marks(args);
    for (const h of await headers(args.ids)) {
      await browser.messages.update(h.id, change);
    }
    return (await headers(args.ids)).map(summary);
  },

  async create_folder(args) {
    const a = await account();
    const top = a.rootFolder ? a.rootFolder.id : a;
    const parent = args.parent ? (await folder(a, args.parent)).id : top;
    return described(await browser.folders.create(parent, args.name));
  },

  async rename_folder(args) {
    const old = await folder(await account(), args.folder);
    if ((old.specialUse || []).length) {
      throw new Error(`${old.path} is a built-in folder and keeps its name.`);
    }
    return described(await browser.folders.rename(old.id, args.name));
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
    await each(all, 200, (some) =>
      browser.messages.move(
        some.map((h) => h.id),
        where.id
      )
    );
    return { count: all.length, folder: where.path };
  },

  async mark_matching(args) {
    const change = marks({ read: args.set_read, flagged: args.set_flagged });
    const all = await expected(args);
    await each(all, 1, ([h]) => browser.messages.update(h.id, change));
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
        answer = { result: await commands[job.command](job.args) };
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
