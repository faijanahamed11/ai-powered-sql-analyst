import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const root = new URL("..", import.meta.url).pathname;
const server = await createServer({
  root,
  server: { middlewareMode: true },
  appType: "custom",
  logLevel: "silent",
});

test.after(async () => {
  await server.close();
});

const EXAMPLE_SQL =
  'SELECT "region", SUM("amount") AS total FROM "csv_workspace"."sales" GROUP BY "region"';

test("Generated SQL section matches Olist styling and renders a Copy SQL button", async () => {
  const { default: GeneratedSqlSection } = await server.ssrLoadModule(
    "/src/GeneratedSqlSection.jsx"
  );

  const olistSource = readFileSync(new URL("../src/App.jsx", import.meta.url), "utf8");
  const preClasses =
    "overflow-x-auto rounded-xl bg-slate-950 p-4 text-sm leading-6 text-green-300";
  assert.ok(olistSource.includes(preClasses));

  const html = renderToStaticMarkup(
    React.createElement(GeneratedSqlSection, {
      sql: EXAMPLE_SQL,
      copied: false,
      onCopy: () => {},
    })
  );

  assert.match(html, /Generated SQL/);
  assert.ok(html.includes(`<pre class="${preClasses}">`));
  assert.ok(html.includes("<code>"));
  assert.ok(html.includes("csv_workspace"));
  assert.ok(html.includes("GROUP BY"));
  assert.match(html, /Copy SQL/);
  assert.match(html, /aria-label="Copy SQL"/);
  assert.doesNotMatch(html, /Copied/);
});

test("Generated SQL section shows copied state and is hidden without SQL", async () => {
  const { default: GeneratedSqlSection } = await server.ssrLoadModule(
    "/src/GeneratedSqlSection.jsx"
  );

  const copiedHtml = renderToStaticMarkup(
    React.createElement(GeneratedSqlSection, {
      sql: EXAMPLE_SQL,
      copied: true,
      onCopy: () => {},
    })
  );
  assert.match(copiedHtml, /Copied/);
  assert.ok(copiedHtml.includes("csv_workspace"));

  assert.equal(
    renderToStaticMarkup(
      React.createElement(GeneratedSqlSection, {
        sql: "",
        copied: false,
        onCopy: () => {},
      })
    ),
    ""
  );
});
