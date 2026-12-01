import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import openapiTS, { astToString } from "openapi-typescript";
import { expect, test } from "vitest";

function normalizeLineEndings(text: string): string {
  return text.replace(/\r\n/g, "\n");
}

test("committed API types match openapi-typescript output from the snapshot", async () => {
  const openapiPath = resolve(process.cwd(), "../backend/openapi/openapi.json");
  const generatedPath = resolve(process.cwd(), "src/api/generated/schema.d.ts");
  const schema = JSON.parse(await readFile(openapiPath, "utf8"));
  const generatedAst = await openapiTS(schema);
  const generatedText = astToString(generatedAst);
  const committedText = await readFile(generatedPath, "utf8");
  const committedBody = committedText.replace(/^\/\*\*[\s\S]*?\*\/\r?\n\r?\n/, "");

  expect(normalizeLineEndings(generatedText)).toBe(normalizeLineEndings(committedBody));
});
