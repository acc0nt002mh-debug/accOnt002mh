import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import openapiTS, { astToString } from "openapi-typescript";
import { expect, test } from "vitest";
import type { components, paths } from "./generated/schema";

type Equal<Actual, Expected> =
  (<Value>() => Value extends Actual ? 1 : 2) extends <Value>() => Value extends Expected
    ? 1
    : 2
    ? (<Value>() => Value extends Expected ? 1 : 2) extends <Value>() => Value extends Actual
      ? 1
      : 2
      ? true
      : false
    : false;
type Assert<T extends true> = T;

export type Health403ProblemResponse = Assert<
  Equal<
    paths["/api/v1/health"]["get"]["responses"][403]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;
export type Health421ProblemResponse = Assert<
  Equal<
    paths["/api/v1/health"]["get"]["responses"][421]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;
export type Health500ProblemResponse = Assert<
  Equal<
    paths["/api/v1/health"]["get"]["responses"][500]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;
export type SystemInfo403ProblemResponse = Assert<
  Equal<
    paths["/api/v1/system/info"]["get"]["responses"][403]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;
export type SystemInfo421ProblemResponse = Assert<
  Equal<
    paths["/api/v1/system/info"]["get"]["responses"][421]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;
export type SystemInfo500ProblemResponse = Assert<
  Equal<
    paths["/api/v1/system/info"]["get"]["responses"][500]["content"]["application/problem+json"],
    components["schemas"]["Problem"]
  >
>;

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
